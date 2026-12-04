from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from data_collector.v32_rights import paid_notice, reviewed_action
from models.train_v32 import UniverseGate, legacy_only_fold, production_fold, require_universe
from portfolio.v3_odd_lot_engine import CORE, INVERSE
from portfolio import v32_evaluation
from portfolio.v3_data import rotation_atr
from portfolio.v32_evaluation import concentration, equal_weight_cathay, measure, random_scores
from portfolio.v32_portfolio import (
    MODES, MarketClose, Regime, V32Executor, catastrophe_stop, cathay_config, replay, scheduled_rebalance,
    slow_bear, time_to_recovery,
)
from twquant.config import load_config
from twquant.market import Bar, Market, dec


NAMES = ("2330", "2454", "2308", "1234", "5678", "5679")


def dates(count):
    start = date(2025, 1, 2)
    return tuple(start + timedelta(days=i) for i in range(count))


def fixture(count, capital=10_000):
    days = dates(count)
    price = dec(100)
    bars = {(day, symbol): Bar(price, price, price, price, 1000, price * 1000, price)
            for day in days for symbol in (*NAMES, CORE, INVERSE)}
    market = Market(days, (*NAMES, CORE, INVERSE), bars)
    cfg = cathay_config(load_config(Path("configs/phase1.toml")), days[-1], capital)
    return cfg, market, bars


def test_cathay_commission_floor_discount_and_stock_etf_tax():
    cfg, market, bars = fixture(1)
    day = market.calendar[0]
    executor = V32Executor(cfg, market, bars, mode=MODES[0])
    assert cfg.cost.commission_rate == dec(".00039900")
    def fill(symbol, shares, side):
        return executor.quote("t", symbol, day, "open", side, shares, dec(100), "fixture")
    assert fill("2330", 1, "buy").fee == 1
    assert fill("2330", 100, "sell").fee == 3
    assert fill("2330", 100, "sell").tax == 30
    assert fill(CORE, 100, "sell").tax == 10
    assert fill(CORE, 100, "buy").tax == 0
    assert fill(CORE, 100, "buy").impact == 25


def test_slow_bear_five_three_reset_and_future_invariance():
    days = dates(219)
    closes = dict(zip(days, [100.] * 200 + [99.] * 4 + [101.] + [98.] * 5 + [110.] * 2 +
                      [97.] + [110.] * 6, strict=True))
    states = slow_bear(closes)
    assert states[days[203]].below == 4 and states[days[203]].regime == Regime.BULL
    assert states[days[208]].below == 4 and states[days[208]].regime == Regime.BULL
    assert states[days[209]].below == 5 and states[days[209]].regime == Regime.BEAR
    assert states[days[211]].above == 2 and states[days[211]].regime == Regime.BEAR
    assert states[days[214]].above == 2 and states[days[214]].regime == Regime.BEAR
    assert states[days[215]].above == 3 and states[days[215]].regime == Regime.BULL
    altered = slow_bear(closes | {day: 1. for day in days[212:]})
    assert all(states[day] == altered[day] for day in days[:212])


def test_true_equity_target_cadence_uses_prior_close_and_has_no_inverse():
    cfg, market, bars = fixture(125)
    days = market.calendar
    assert [i for i in range(125) if scheduled_rebalance(i, 2)] == [2, 62, 122]
    states = slow_bear(dict.fromkeys(days, 100.))
    scores = {days[2]: {**dict(zip(NAMES, reversed(range(len(NAMES))), strict=True)), INVERSE: 100},
              days[3]: {"5679": 10}}
    executor = replay(cfg, market, bars, states, scores, {}, {}, days[0], days[-1], mode=MODES[2], anchor=2)
    assert all(fill.session > days[2] for fill in executor.result.fills)
    assert all(fill.session >= days[63] for fill in executor.result.fills if fill.symbol == "5679")
    assert all(fill.symbol != INVERSE for fill in executor.result.fills)
    assert executor.stock_slots == 4
    assert V32Executor(*fixture(5, 500_000), mode=MODES[2]).stock_slots == 5


def test_coresat_target_50_percent_and_bear_only_defense_orders_next_session():
    cfg, market, bars = fixture(8)
    days = market.calendar
    for mode in MODES[:2]:
        executor = V32Executor(cfg, market, bars, mode=mode)
        score = dict(zip(NAMES, reversed(range(len(NAMES))), strict=True))
        executor.step(days[0], [])
        executor.after_close(days[0], MarketClose(days[0], 100., 95., 0, 5, Regime.BULL), score, {}, rebalance=True)
        assert executor.targets[CORE].notional == 5000
        assert executor.targets[CORE].rank == 0
        assert len(executor.targets) == 4
        assert executor.result.fills == []
        executor.step(days[1], [])
        assert executor.positions[CORE].remaining == 50
        bear = MarketClose(days[1], 90., 95., 5, 0, Regime.BEAR)
        executor.after_close(days[1], bear, score, {}, rebalance=False)
        assert not any(f.side == "sell" for f in executor.result.fills)
        if executor.always_on:
            assert executor.prior_regime == Regime.BULL
            assert all(t.pending is None for t in executor.positions.values())
        else:
            assert executor.targets[CORE].notional == executor.result.equity[-1].equity * dec(".35")
            executor.step(days[2], [])
            assert set(executor.positions) == {CORE}
            assert all(f.session == days[2] for f in executor.result.fills if f.side == "sell")
            assert executor.result.equity[-1].pending_credit_t2 > 0


def test_time_to_recovery_strict_new_high_and_censoring():
    days = [date(2025, 1, day) for day in (2, 3, 6, 7, 8, 9)]
    equity = [SimpleNamespace(session=day, equity=dec(value))
              for day, value in zip(days, (100, 110, 70, 110, 105, 111), strict=True)]
    recovery = time_to_recovery(equity)
    assert recovery["trough"] == "2025-01-06"
    assert recovery["trading_days"] == recovery["calendar_days"] == 3
    censored = time_to_recovery(equity[:-1])
    assert censored["trading_days"] is None and censored["observed_trading_days"] == 2
    assert time_to_recovery(equity[:2])["trading_days"] == 0


def test_control_replay_uses_same_cash_costs_and_reconciles_pnl():
    cfg, market, bars = fixture(8)
    days = market.calendar
    stocks = Market(days, NAMES, {key: bar for key, bar in bars.items() if key[1] in NAMES})
    equally = equal_weight_cathay(cfg, stocks, bars, days, anchor=0)
    assert len(equally.fills) == len(NAMES)
    assert all(f.session == days[1] and f.fee == 1 for f in equally.fills)
    series = {days[0]: dict(zip(NAMES, range(len(NAMES)), strict=True))}
    np.testing.assert_equal(random_scores(series, 17), random_scores(series, 17))
    executor = replay(cfg, market, bars, slow_bear(dict.fromkeys(days, 100.)), series, {}, {}, days[0], days[-1],
                      mode=MODES[3], anchor=0)
    stats = measure(executor.result, 10_000, MODES[3])
    audit = concentration(executor, dec(10_000), {"2330": "半導體"})
    assert pytest.approx((audit["core_pnl"] + sum(audit["stock_pnl"].values())) / 10_000) == stats["net_total_return"]


def test_catastrophe_stop_fixed_floor_or_volatility():
    assert catastrophe_stop(dec(100), dec(100), dec(1)) == dec(80)
    assert catastrophe_stop(dec(100), dec(100), dec(8)) == dec(60)
    assert catastrophe_stop(dec(100), dec(100), dec(21)) is None


def test_full_active_parks_cash_when_top_ranked_stock_cannot_buy_one_share():
    cfg, market, bars = fixture(3)
    for day in market.calendar:
        bars[day, "2330"] = Bar(*([dec(4595)] * 4), 1000, dec(4_595_000), dec(4595))
    days = market.calendar
    states = slow_bear(dict.fromkeys(days, 100.))
    scores = {days[0]: dict(zip(NAMES, reversed(range(len(NAMES))), strict=True))}
    executor = replay(cfg, market, bars, states, scores, {}, {}, days[0], days[-1], mode=MODES[3], anchor=0)
    assert "2330" not in executor.positions
    assert 0 < executor.positions[CORE].remaining < 30
    assert executor.result.equity[-1].buying_power < 1000


def test_drawdown_guard_halves_new_targets_without_repeated_daily_topups():
    cfg, market, bars = fixture(6)
    days = market.calendar
    executor = V32Executor(cfg, market, bars, mode=MODES[0], throttle=True)
    executor.high_water = dec(13_000)
    states = slow_bear(dict.fromkeys(days, 100.))
    for i, day in enumerate(days):
        executor.step(day, [])
        executor.after_close(day, states[day], {"2330": 1.}, {}, rebalance=i == 0)
        if i == 0:
            assert executor.targets[CORE].notional == 2500
    assert executor.positions[CORE].remaining == 25
    assert executor.throttled_days == len(days)


def test_stock_stop_tracks_closes_even_when_entry_open_is_higher():
    cfg, market, bars = fixture(4)
    start, entry, after, end = market.calendar
    bars[entry, "2330"] = Bar(*map(dec, (120, 120, 100, 100)), 1000, dec(100_000), dec(110))
    bars[after, "2330"] = Bar(*([dec(95)] * 4), 1000, dec(95_000), dec(100))
    states = slow_bear(dict.fromkeys(market.calendar, 100.))
    executor = replay(cfg, market, bars, states, {start: {"2330": 1}}, {after: {"2330": 1}}, {},
                      start, end, mode=MODES[1], anchor=0)
    assert executor.positions["2330"].entry.price == dec(120)
    assert executor.peaks["2330"] == dec(100)
    assert not any(f.side == "sell" for f in executor.result.fills)


def test_gate_refuses_incomplete_bundle_before_training():
    with pytest.raises(UniverseGate, match="78/120"):
        require_universe({"symbols": np.arange(78)}, None, None)


def test_paid_rights_with_cash_preserve_payout_and_exclude_free_share_events():
    day = date(2024, 7, 17)
    row = dict(stock_id="6187", StockExDividendTradingDate=str(day), StockEarningsDistribution="0",
               StockStatutorySurplus="0", TotalNumberOfCashCapitalIncrease="6250000", CashIncreaseSubscriptionpRrice="223",
               CashEarningsDistribution=".9818889", CashStatutorySurplus=".49094445", CashExDividendTradingDate=str(day),
               AnnouncementDate="2024-07-10", AnnouncementTime="17:16:32", CashDividendPaymentDate="2024-08-02")
    reference = dict(date=str(day), stock_id="6187", reference="258.50", lower="231.00", upper="284.00", source="official")
    fields = dict(shares_per_thousand="0", paid_share_total="6250000", cash_per_share="1.47283335")
    notice = paid_notice([row], "6187", day)
    action = reviewed_action(reference, fields, notice, "detail")
    assert action["cash_per_old"] == "1.47283335" and action["pay_date"] == "2024-08-02"
    assert action["announced_at"] == "2024-07-10T17:16:32" and action["kind"] == "rights_offering"
    assert paid_notice([row | {"StockEarningsDistribution": "1"}], "6187", day) is None
    assert paid_notice([row | {"AnnouncementDate": str(day)}], "6187", day) is None
    with pytest.raises(ValueError, match="Official and issuer terms"):
        reviewed_action(reference, fields | {"paid_share_total": "6250001"}, notice, "detail")


def test_frozen_new_cohort_and_production_purge_only_use_allowed_rows():
    idx = np.array([100, 100, 100, 200, 200, 300, 300, 399, 399])
    end = np.array([161, 161, 161, 261, 261, 361, 361, -1, -1])
    data = dict(dates=np.arange(401), signal_index=idx, target_end_index=end,
                y_rank=np.full(9, .5), y_rank_60d=np.full(9, .5), y_return=np.arange(9, dtype=float),
                symbol_index=np.array([0, 1, 2, 0, 2, 0, 2, 0, 2]), symbol_is_new=np.array([False, False, True]),
                macro_by_date=np.repeat(np.arange(401)[:, None], 4, axis=1))
    fit = production_fold(data)
    assert fit["train"] == [0, 1, 2, 3, 4]
    assert fit["predict"] == [7, 8]
    mutated = dict(data, macro_by_date=data["macro_by_date"].copy())
    mutated["macro_by_date"][201:] += 50_000
    assert production_fold(mutated)["macro_scaler"] == fit["macro_scaler"]
    legacy, freeze = legacy_only_fold(data, {"train": [0, 1, 2], "predict": [3, 4]})
    assert freeze["train"] == [0, 1]
    assert freeze["predict"] == [4, 6, 8]
    assert list(legacy["y_rank"][:3]) == [0., 1., .5]


def test_evaluation_report_smoke_with_in_memory_synthetic_inputs(tmp_path, monkeypatch):
    from models.train_v32 import SCORES

    starts = (date(2019, 1, 2), date(2024, 1, 2))
    calendar = tuple(day + timedelta(days=i) for day in starts for i in range(7))
    regular = dec(100)
    charts = {(day, symbol): Bar(regular, regular, regular, regular, 1000, regular * 1000, regular)
              for day in calendar for symbol in (*NAMES, CORE)}
    benchmark = {day: dec(100 + i) for i, day in enumerate(calendar)}
    stocks = Market(calendar, NAMES, {key: bar for key, bar in charts.items() if key[1] in NAMES},
                    benchmark=benchmark)
    market = Market(calendar, (*NAMES, CORE), charts, benchmark=benchmark)
    cfg = load_config(Path("configs/phase1.toml"))
    scores = pd.DataFrame([dict(signal_date=day, symbol=s, new_stock=s == NAMES[-1], **dict.fromkeys(SCORES, i))
                           for day in starts for i, s in enumerate(NAMES)])
    states = slow_bear(dict.fromkeys(calendar, 100.))
    monkeypatch.setattr(v32_evaluation, "load_bundle_v32", lambda _: ({"symbols": NAMES}, [], {"bundle_sha256": "test"}))
    monkeypatch.setattr(v32_evaluation, "require_universe", lambda *_: None)
    monkeypatch.setattr(v32_evaluation, "authenticated_scores", lambda _, __, name: (
        scores if name == "oof" else scores[scores.new_stock], {"diagnostics": {}}))
    monkeypatch.setattr(v32_evaluation, "stock_input", lambda: (cfg, stocks))
    monkeypatch.setattr(v32_evaluation, "market_with_core", lambda _: market)
    monkeypatch.setattr(v32_evaluation, "market_inputs", lambda *_: (states, {}, {}))
    monkeypatch.setattr(v32_evaluation, "verified_archive", lambda *_: (charts, {"synthetic": True}))
    monkeypatch.setattr(v32_evaluation, "RANDOM_SEEDS", (0, 1))
    result = v32_evaluation.evaluate(tmp_path)
    assert set(result["winners"]) == {"10000", "500000"}
    assert result["pure_oos"]["10000"]["concentration"]["core_pnl"] == 0
    assert len(result["results"]["Dev (2019–2023)"]["10000"]["random_distribution"]["net_returns"]) == 2
    assert (tmp_path / "v32_report.md").is_file() and (tmp_path / "v32_report.json").is_file()


def test_real_market_entry_points_apply_the_date_cap_once(monkeypatch):
    _, stocks, bars = fixture(30)
    for i, day in enumerate(stocks.calendar):
        p = dec(100 + i)
        bars[day, "2330"] = Bar(p, p + 1, p - 2, p, 1000, 1000 * p, p,
                                available_at=datetime.combine(day, time(17, 30)))
    base = load_config(Path("configs/phase1.toml"))
    monkeypatch.setattr(v32_evaluation, "verified_market", lambda: (base, stocks))
    monkeypatch.setattr(v32_evaluation, "merge_accepted", lambda market, _: market)
    cfg, market = v32_evaluation.stock_input()
    states, atr, _ = v32_evaluation.market_inputs(cfg, market)
    latest = market.calendar[-1]
    assert latest in states and latest in atr
    assert atr[latest]["2330"] == rotation_atr(base, stocks)[latest]["2330"] == pytest.approx(3)
    executable = cathay_config(cfg, latest, 10_000)
    assert executable.admits_session(latest)
    assert not executable.admits_session(latest + timedelta(days=1))
