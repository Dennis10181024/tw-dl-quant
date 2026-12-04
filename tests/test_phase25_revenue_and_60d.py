from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import bar, market
from data_collector.monthly_revenue import DATASET, parse_revenue, shift_month
from ml_dataset.ranking_dataset_v25 import (
    EMBARGO, HORIZON, MACRO_SLICE, REVENUE_SLICE, available_index, build_panel_v25,
    revenue_features, walk_forward_v25,
)
from models.rankers import tabular_v25
from portfolio.ranking_audit_v25 import classify_lots, lot_totals
from portfolio.topk_vol_managed import (
    V25_RULES, PortfolioExecutor, gross_exposure, label_opens, rebalance_indices, replay, smooth_scores,
)
from test_ranking_and_portfolio import _plan, trending_market, weekdays
from twquant.market import dec
from twquant.sources import Client


def test_revenue_current_month_mutation_changes_zero_before_availability():
    days = tuple(date(2023, 2, d) for d in (6, 7, 8, 9, 10, 15, 16, 17))
    month = date(2023, 1, 1)
    rows = {shift_month(month, i): 1_000 + i * 10 for i in range(-14, 1)}
    before = revenue_features(days, rows)
    changed = revenue_features(days, rows | {month: 5_999})
    cut = available_index(days, month)
    assert cut == 5 and days[cut] == date(2023, 2, 15)
    np.testing.assert_array_equal(before[:cut], changed[:cut])
    assert changed[cut, 0] == 3.0
    assert changed[cut, 1] == pytest.approx(5999 / 990 - 1)
    assert before[cut, 2] == pytest.approx((980 + 990 + 1000) / (860 + 870 + 880) - 1)
    assert before[cut, 3] == pytest.approx(before[cut, 0] - before[cut, 2])
    assert before[cut, 4] == pytest.approx(1000 / np.mean(np.arange(890, 1001, 10)) - 1)
    assert changed[cut, -1] == 0
    missing = revenue_features(days, {m: v for m, v in rows.items() if m != month})
    assert np.isnan(missing[cut:, :-1]).all() and np.all(missing[cut:, -1] == 1)


def test_source_only_allows_revenue_warmup_and_preserves_signed_values(cfg, tmp_path):
    client = Client(Path(tmp_path), cfg, offline=True)
    with pytest.raises(ValueError, match="development period"):
        client.finmind("TaiwanStockPrice", "2330", date(2014, 2, 1), date(2023, 12, 31))
    with pytest.raises(ValueError, match="development period"):
        client.finmind(DATASET, "2330", date(2014, 2, 1), date(2024, 1, 1))
    valid = dict(stock_id="2881", revenue_year=2022, revenue_month=10, revenue=-123, date="2022-11-01")
    assert parse_revenue([valid], "2881") == {date(2022, 10, 1): -123}
    with pytest.raises(ValueError, match="Unexpected monthly revenue"):
        parse_revenue([valid | dict(date="2024-01-01")], "2881")


def test_macro_is_not_cross_sectionally_ranked_and_scaler_ignores_validation(cfg):
    original = trending_market()
    bars = original.bars.copy()
    for i in range(270, 301, 4):
        day = original.calendar[i]
        bars[day, "AA"] = bar(day, 80, 81, 79, 80, 80, exempt=True)
    panel = build_panel_v25(cfg, replace(original, bars=bars), {})
    tab, signal = [], []
    for i in range(255, 310):
        _, rows = panel.features(i, panel.eligible_features(i))
        tab.extend(rows)
        signal.extend([i] * len(rows))
        assert np.all(rows[:, MACRO_SLICE] == panel.macro[i])
    data = {"X_tab": np.asarray(tab), "signal_index": np.asarray(signal)}
    raw = data["X_tab"][:, MACRO_SLICE]
    assert np.all(np.std(raw, axis=0) > 0)
    assert not np.any(np.all(raw == 0.5, axis=0))
    train = np.flatnonzero(data["signal_index"] < 290)
    tree, net, fitted = tabular_v25(data, train)
    perturbed = data["X_tab"].copy()
    perturbed[data["signal_index"] >= 290, MACRO_SLICE] += 1000
    _, _, repeat = tabular_v25(data | {"X_tab": perturbed}, train)
    assert fitted == repeat
    unique = np.unique(data["signal_index"][train], return_index=True)[1]
    np.testing.assert_allclose(tree[train[unique], MACRO_SLICE].mean(axis=0), 0, atol=2e-13)
    assert np.isnan(tree[:, REVENUE_SLICE]).all()
    assert np.all(net[:, REVENUE_SLICE] == 0) and np.all(net[:, -5:] == 0)


def test_sixty_trading_day_labels_are_purged_and_embargoed_by_exchange_index():
    calendar = weekdays(date(2015, 1, 1), 2347)
    signal = np.arange(len(calendar))
    last = signal + HORIZON + 1
    labelled = np.where(last < len(calendar), 0.6, np.nan)
    last = np.where(np.isfinite(labelled), last, -1)
    assert HORIZON == EMBARGO == 60
    folds = walk_forward_v25(calendar, signal, last, labelled)
    for fold in folds:
        start, end = [calendar.index(date.fromisoformat(fold[name]))
                      for name in ("validation_start", "validation_end")]
        train, val, predict = (np.asarray(fold[k]) for k in ("train", "validation", "predict"))
        assert train.size and val.size and predict.size
        assert last[train].max() == start - EMBARGO - 1
        assert np.array_equal(train, np.flatnonzero((last >= 0) & (last < start - EMBARGO)))
        assert np.all(last[val] == signal[val] + 61) and np.all(last[val] <= end)
        assert set(train).isdisjoint(predict) and np.all(signal[predict] >= start)
    assert 0 < sum(last[folds[-1]["predict"]] == -1)


def test_60_day_endpoint_uses_shared_limit_locks(cfg):
    days = weekdays(date(2023, 7, 3), 64)
    candles = {(days[1], "BB"): (110, 110, 110, 110),
               (days[61], "CC"): (90, 90, 90, 90)}
    m = market(days, candles, symbols=("AA", "BB", "CC"))
    panel = SimpleNamespace(calendar=days, symbols=m.symbols, adjusted_open=np.full((64, 3), 100.))
    assert label_opens(cfg, m, panel, 0, 61, [0, 1, 2]) == {0}


def test_exposure_cadence_and_percentile_ema_on_shared_ledger(cfg):
    days = weekdays(date(2019, 1, 2), 85)
    symbols = tuple(f"S{i}" for i in range(8))
    moves = {(day, symbol): (25, 25, 25, 25, 25) for day in days for symbol in symbols}
    m = market(days, moves, symbols=symbols)
    shape = (len(days), len(symbols))
    panel = SimpleNamespace(calendar=days, symbols=symbols, taiex=np.full(len(days), 110.),
                            taiex_sma200=np.full(len(days), 100.), taiex_vol20=np.full(len(days), 0.22),
                            close=np.full(shape, 25.), sma120=np.full(shape, 24.), atr20=np.full(shape, 1.),
                            vol20=np.full(shape, 0.20), raw_scale=np.ones(shape), tradable=np.ones(shape, dtype=bool))
    calls = []

    def scores(day):
        calls.append(day)
        return {s: i * 17 for i, s in enumerate(symbols)}

    result, plans = replay(cfg, m, panel, scores, "fixture", days[0], days[-1], V25_RULES)
    assert calls == [days[i] for i in rebalance_indices(days, days[0], days[-1], V25_RULES)]
    assert calls == [days[0], days[40], days[80]]
    assert len(plans) == 8 and all(p.execution_date == days[1] for p in plans)
    assert result.equity[1].market_value / result.equity[1].equity > dec("0.80")
    assert result.equity[1].pending_debit_t2 > 0 and result.equity[2].pending_debit_t1 > 0
    assert result.equity[3].pending_debit_t1 == 0 and result.equity[3].pending_debit_t2 == 0
    assert all(day.buying_power >= 0 for day in result.equity)
    assert gross_exposure(None, .24, 101, 100, V25_RULES) == 0.95
    assert gross_exposure(None, .90, 101, 100, V25_RULES) == pytest.approx(.95 * .55)
    assert gross_exposure(None, .24, 100, 100, V25_RULES) == 0.30
    a = smooth_scores({"A": 90, "B": 10}, {}, 0.5)
    assert a == {"A": 1, "B": 0}
    assert smooth_scores({"A": 1, "B": 10_000}, a, 0.5) == {"A": 0.5, "B": 0.5}


def test_v25_rotation_waits_for_two_day_sale_settlement(cfg, days):
    cfg = replace(cfg, risk=SimpleNamespace(**(vars(cfg.risk) | {"initial_cash": 110000})))
    executor = PortfolioExecutor(cfg, market(days, symbols=("AA", "BB")), replace(V25_RULES, k=1))
    executor.step(days[0], [])
    executor.submit(_plan("AA", days[0], days[1], "buy"))
    executor.step(days[1], [])
    executor.submit(_plan("AA", days[1], days[2], "exit"))
    replacement = _plan("BB", days[1], days[2], "buy")
    executor.submit(replacement)
    for day in days[2:]:
        executor.step(day, [])
    assert result_sides(executor) == [(days[1], "buy"), (days[2], "sell"), (days[4], "buy")]
    assert replacement.attempts == 3
    assert executor.result.equity[2].pending_credit_t2 > 0
    assert executor.result.equity[3].pending_credit_t1 > 0


def result_sides(executor):
    return [(fill.session, fill.side) for fill in executor.result.fills]


def test_lot_audit_separates_cap_target_and_cash(cfg, days):
    names = ("2330", "2454", "3008")
    moves = {(days[1], s): (700, 700, 700, 700, 700) for s in names}
    m = market(days, moves, symbols=names)
    common = dict(signal_date=days[0], planned_open=days[1], trend_eligible=True, held_shares=0,
                  executable_buy_day=days[1], buying_power_at_attempt=1_000_000, one_lot_payable=702_000)
    observations = [
        dict(common, symbol="2330", signal_equity=3_000_000, target_weight=.2, uncapped_weight=.25),
        dict(common, symbol="2454", signal_equity=10_000_000, target_weight=.06, uncapped_weight=.06),
        dict(common, symbol="3008", signal_equity=3_000_000, target_weight=.2, uncapped_weight=.25,
             buying_power_at_attempt=650_000),
    ]
    plans = [_plan(s, days[0], days[1], "buy") for s in names]
    classify_lots(m, observations, plans, cfg.risk.lot_size)
    result = lot_totals(observations)
    assert result["cap_block"] == 2 and result["cap_only"] == 1 and result["target_weight_block"] == 1
    assert result["focus"]["2330"]["cap_only"] == 1 and observations[2]["cap_only"] is False
