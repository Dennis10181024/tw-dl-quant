from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path

import pytest

from conftest import bar, market, signal
from twquant.config import execution_config
from twquant.data import normalize
from twquant.engine import Executor, run
from twquant.market import Action, dec
from twquant.settlement import Settlement
from twquant.sources import Client, FINMIND, QuotaExceeded
from twquant.training import select_device
from twquant.universe import formation_roster, load_lifecycle, load_universe, roster_memberships


def test_cash_reduction_halt_resume_uses_reference_and_reconciles_after_t2(cfg, days):
    event = Action(days[4], "AA", datetime.combine(days[0], time(10)), dec("97.50"),
                   dec(2), days[4], dec("0.8"), days[4], kind="cash_reduction",
                   replace_all_shares=True, lower=dec("87.80"), upper=dec("107"))
    events = {(days[4], "AA"): event}
    m = market(days, {(day, "AA"): (80, 81, 79, 80, 80) for day in days[:2]}
               | {(days[2], "AA"): None, (days[3], "AA"): None,
                  (days[4], "AA"): (98, 99, 97, 98, 97.5)},
               actions=events, status={(days[2], "AA"): "halt", (days[3], "AA"): "halt"})
    cfg.exit.max_sessions = 2
    exe = Executor(cfg, m, "A", isolated=True, reference_lots=5)
    for day in days:
        exe.step(day, [signal(days[0])] if day == days[1] else [])
    trade = exe.result.trades[0]
    assert not m.is_tradable(days[2], "AA")
    assert (trade.exits[0].session, trade.exits[0].price, trade.exits[0].shares) == (days[4], 98, 4000)
    assert trade.dividends == 10000
    assert trade.gross_pnl == 2000
    assert exe.result.equity[4].pending_credit_t2 == trade.exits[0].cash_change
    assert exe.result.equity[4].equity == cfg.risk.initial_cash + trade.net_pnl


def test_reverse_split_preserves_gross_value_before_exit(cfg, days):
    event = Action(days[2], "AA", datetime.combine(days[0], time(10)), dec(200),
                   shares_per_old=dec("0.5"), delivery_date=days[2], kind="split", replace_all_shares=True)
    m = market(days[:3], {(days[2], "AA"): (200, 200, 200, 200, 200)},
               actions={(days[2], "AA"): event})
    cfg.exit.max_sessions = 2
    exe = Executor(cfg, m, "A", isolated=True, reference_lots=2)
    for day in m.calendar:
        exe.step(day, [signal(days[0])] if day == days[1] else [])
    trade = exe.result.trades[0]
    assert trade.exits[0].shares == 1000
    assert trade.gross_pnl == 0
    assert trade.net_pnl == -trade.costs


def test_cash_merger_removes_shares_without_fabricating_exchange_liquidity(cfg, days):
    event = Action(days[3], "AA", datetime.combine(days[0], time(10)), dec(101), dec(101),
                   kind="cash_merger", merger_tax_rate=dec("0.003"))
    m = market(days, {(days[3], "AA"): None, (days[4], "AA"): None},
               actions={(days[3], "AA"): event}, status={(days[3], "AA"): "delisted"})
    t = run(cfg, m, {days[0]: [signal(days[0])]}, "A", isolated=True)
    exit_ = t.trades[0].exits[0]
    assert (exit_.phase, exit_.side, exit_.price, exit_.tax) == ("corporate", "redeem", 101, 303)
    assert t.trades[0].remaining == 0
    assert t.trades[0].net_pnl == 505
    assert t.equity[-1].market_value == 0
    assert t.equity[-1].cash == cfg.risk.initial_cash - 100192
    assert t.equity[-1].undated_receivables == 100697
    assert t.equity[-1].pending_credit_t2 == 0


def test_fractional_refund_without_verified_payment_is_not_buying_power(cfg, days):
    event = Action(days[2], "AA", datetime.combine(days[0], time(10)), dec(100),
                   shares_per_old=dec("1.00055"), delivery_date=days[2], kind="stock_dividend",
                   fractional_price=dec(10), fractional_round_down=True)
    m = market(days, actions={(days[2], "AA"): event})
    exe = Executor(cfg, m, "A", isolated=True)
    for day in m.calendar:
        exe.step(day, [signal(days[0])] if day == days[1] else [])
    trade = exe.result.trades[0]
    assert trade.remaining == 1000 and trade.dividends == 5
    assert exe.result.equity[-1].receivables == 5
    assert exe.result.equity[-1].undated_receivables == 5
    assert exe.result.equity[-1].buying_power == cfg.risk.initial_cash + trade.entry.cash_change


def test_explicit_ex_right_open_band_not_naive_percentage(cfg, days):
    first, ex = days[:2]
    source = [dict(date=str(first), stock_id="2330", open=85, max=85, min=85, close=85,
                   Trading_Volume=100, Trading_money=8500, spread=0),
              dict(date=str(ex), stock_id="2330", open=77.1, max=84.7, min=68.7, close=77.1,
                   Trading_Volume=100, Trading_money=7710, spread=0)]
    market_meta = dict(start=str(first), end=str(ex), symbols=["2330"])
    review = dict(actions=[
        dict(session=str(ex), symbol="2330", announced_at=f"{first}T12:00", reference="77.1",
             lower="68.7", upper="84.7", source="official unit-test fixture"),
    ])
    crosscheck = {"2330": [[f"{first.year - 1911}/{first:%m/%d}", "100", "8500", "85", "85", "85", "85"]]}
    inputs = dict(calendar=[{"date": str(day)} for day in (first, ex)], prices=source,
                  benchmark=[dict(date=str(day), stock_id="TAIEX", price=100) for day in (first, ex)])
    normalized = normalize(cfg, inputs, crosscheck, market_meta, review)
    assert normalized.bars[ex, "2330"].bounds(ex) == (dec("68.7"), dec("84.7"))
    assert not market_meta["quality"]["critical"]
    source[1]["max"] = 85
    normalize(cfg, inputs, crosscheck, market_meta, review)
    assert any("OHLC beyond bounds" in item for item in market_meta["quality"]["critical"])


def test_typhoon_rescheduled_cash_dividend_uses_next_trading_session(cfg, days):
    first, canceled, next_open = days[:3]
    symbol = "2330"
    price_source = (
        dict(date=str(first), stock_id=symbol, open=100, max=100, min=100, close=100,
             Trading_Volume=100, Trading_money=10000, spread=0),
        dict(date=str(next_open), stock_id=symbol, open=98, max=99, min=97, close=98,
             Trading_Volume=100, Trading_money=9800, spread=0),
    )
    inputs = dict(prices=price_source, calendar=[{"date": str(day)} for day in (first, next_open)],
                  benchmark=[dict(date=str(day), stock_id="TAIEX", price=100) for day in (first, next_open)],
                  dividends=[dict(stock_id=symbol, CashExDividendTradingDate=str(canceled),
                                  CashEarningsDistribution=2, CashStatutorySurplus=0,
                                  CashDividendPaymentDate=str(days[-1]), AnnouncementDate=str(first),
                                  AnnouncementTime="18:30:00")])
    market_meta = dict(start=str(first), end=str(next_open), symbols=[symbol])
    source = "official historical test source"
    review = dict(
        references=[dict(date=str(canceled), stock_id=symbol, reference=98, lower=88.2, upper=107.5,
                         category="息", cash_per_share=2, source=source)],
        reschedules=[dict(date=str(canceled), stock_id=symbol, effective=str(next_open), source=source)],
    )
    cross = {symbol: [[f"{first.year - 1911}/{first:%m/%d}", "100", "10000", "100", "100", "100", "100"]]}
    m = normalize(cfg, inputs, cross, market_meta, review)
    assert list(m.actions) == [(next_open, symbol)]
    assert m.actions[next_open, symbol].cash_per_old == 2
    assert m.bars[next_open, symbol].reference == 98
    assert market_meta["quality"]["rescheduled_ex_dates"] == 1
    assert market_meta["quality"]["critical"] == []


def test_t2_settlement_groups_buys_and_sales_without_using_pending_sale():
    ledger = Settlement(dec(100))
    ledger.advance(0)
    ledger.record(dec(-80))
    ledger.record(dec(70))
    assert ledger.balances() == (100, 0, 80, 0, 70, 20)
    assert ledger.cash == 90
    with pytest.raises(ValueError, match="settled buying power"):
        ledger.record(dec(-21))
    ledger.advance(1)
    assert ledger.balances() == (100, 80, 0, 70, 0, 20)
    ledger.advance(2)
    assert ledger.balances() == (90, 0, 0, 0, 0, 90)


def test_odd_lot_requires_separate_observation_and_matches_actual_time(cfg, days):
    config = load_universe(Path("configs/universe.yaml"))
    odd = execution_config(cfg, config, "odd_lot")
    whole = execution_config(cfg, config, "whole_lot")
    m = market(days)
    without = run(odd, m, {days[0]: [signal(days[0])]}, "A")
    assert without.events[0]["reason"] == "odd_lot_bar_unavailable"
    real = replace(bar(days[1], 101, 102, 99, 100), opening_time=time(9, 10, 5))
    m = replace(m, odd_bars={(days[1], "AA"): real})
    odd_result = run(odd, m, {days[0]: [signal(days[0])]}, "A", isolated=True)
    entry = odd_result.trades[0].entry
    assert (entry.shares, entry.price, entry.executed_at.time()) == (100, 101, time(9, 10, 5))
    w = Executor(whole, m, "A").quote("X", "AA", days[1], "open", "buy", 1000, dec(5), "test")
    o = Executor(odd, m, "A").quote("X", "AA", days[1], "open", "buy", 1, dec(5), "test")
    assert (w.fee, w.impact, o.fee, o.impact) == (20, 5, 1, dec("0.02"))


def test_point_in_time_formation_and_terminal_record(tmp_path):
    config = load_universe(Path("configs/universe.yaml"))
    date_ = config["selection"]["formation_session"]
    quotes = {"TWSE": {"2311": ["", "10", "900", "16", "16", "16", "16"],
                       "2317": ["", "10", "800", "30", "30", "30", "30"],
                       "2454": ["", "10", "1500", "12", "12", "12", "12"]},
              "TPEx": {"1234": ["", "10", "800", "30", "30", "30", "30"]}}
    roster = formation_roster(quotes, config, "dev_pool_50")
    assert list(roster) == ["2311", "2317", "1234"]
    path = tmp_path / "lifecycle.csv"
    header = "market,symbol,event,effective,announced_at,source\n"
    path.write_text(header + "TWSE,2311,merger,2018-04-30,2018-01-01T18:30,https://www.twse.com.tw/example\n",
                    encoding="utf-8-sig")
    rows = load_lifecycle(path, date_, date(2023, 12, 31))
    assert roster_memberships(roster, date_, rows)[0]["last_session"] == "2018-04-29"
    path.write_text(header + "TWSE,2311,merger,2024-01-02,,https://www.twse.com.tw/example\n",
                    encoding="utf-8-sig")
    with pytest.raises(ValueError, match="sealed"):
        load_lifecycle(path, date_, date(2023, 12, 31))


def test_quota_survives_a_new_downloader_process(tmp_path, cfg):
    cfg.data.maximum_requests_per_hour = 1
    Client(tmp_path, cfg).reserve(FINMIND)
    with pytest.raises(QuotaExceeded, match="hourly quota"):
        Client(tmp_path, cfg).reserve(FINMIND)


def test_explicit_cuda_rejects_missing_sm120_while_auto_can_fallback():
    class CUDA:
        def is_available(self):
            return True

        def get_device_capability(self):
            return (12, 0)

        def get_arch_list(self):
            return ["sm_90"]

    class Torch:
        cuda = CUDA()
        device = str

    with pytest.raises(ValueError, match="sm_120"):
        select_device("cuda", Torch())
    assert select_device("auto", Torch()) == "cpu"
    assert select_device("cpu", Torch()) == "cpu"
