from datetime import date, datetime

import pytest

from conftest import market, signal
from twquant.analytics import metrics
from twquant.engine import Executor, run
from twquant.market import Action, Membership, dec, limits, price_on_tick


@pytest.mark.parametrize("raw,lower,upper", [
    ("9.999", "9.99", "10"), ("10.001", "10", "10.05"),
    ("49.99", "49.95", "50"), ("50.01", "50", "50.1"),
    ("99.99", "99.9", "100"), ("100.01", "100", "100.5"),
    ("499.99", "499.5", "500"), ("500.01", "500", "501"),
    ("999.99", "999", "1000"), ("1000.01", "1000", "1005"),
])
def test_tick_ladder(raw, lower, upper):
    assert price_on_tick(dec(raw)) == dec(lower)
    assert price_on_tick(dec(raw), up=True) == dec(upper)


def test_2015_price_limit_change():
    assert limits(date(2015, 5, 29), dec(100)) == (dec(93), dec(107))
    assert limits(date(2015, 6, 1), dec(100)) == (dec(90), dec(110))
    assert limits(date(2023, 1, 3), dec("40.6")) == (dec("36.55"), dec("44.65"))
    assert limits(date(2023, 1, 3), dec("0.02")) == (dec("0.01"), dec("0.03"))


def test_next_open_ignores_future_range(cfg, days):
    first = market(days, {(days[1], "AA"): (101, 102, 98, 100)})
    second = market(days, {(days[1], "AA"): (101, 109, 92, 93)})
    signals = {days[0]: [signal(days[0])]}
    a = run(cfg, first, signals, "A")
    b = run(cfg, second, signals, "A")
    assert a.trades[0].entry == b.trades[0].entry
    assert a.trades[0].entry.session == days[1]
    assert a.trades[0].entry.price == dec(101)
    assert a.equity[0].cash == dec(cfg.risk.initial_cash)


def test_broker_fee_tax_and_impact(cfg, days):
    exe = Executor(cfg, market(days), "A")
    buy = exe.quote("t", "AA", days[0], "open", "buy", 1000, dec(100), "test")
    sell = exe.quote("t", "AA", days[0], "open", "sell", 1000, dec(100), "test")
    cheap = exe.quote("t", "AA", days[0], "open", "buy", 1000, dec(5), "test")
    assert (buy.fee, buy.tax, buy.impact, buy.cash_change) == (142, 0, 50, -100192)
    assert (sell.fee, sell.tax, sell.impact, sell.cash_change) == (142, 300, 50, 99508)
    assert cheap.fee == 20


def test_open_limit_up_even_if_it_later_unlocks(cfg, days):
    key = days[1], "AA"
    m = market(days[:2], {key: (110, 110, 105, 105)})
    result = run(cfg, m, {days[0]: [signal(days[0])]}, "A")
    assert result.fills == []
    assert result.events[0]["reason"] == "open_limit_up"


def test_locked_gap_waits_then_sells_at_next_open(cfg, days):
    m = market(days, {(days[2], "AA"): (90, 90, 90, 90),
                      (days[3], "AA"): (86, 90, 85, 88, 90),
                      (days[4], "AA"): (89, 92, 88, 90, 88)})
    result = run(cfg, m, {days[0]: [signal(days[0])]}, "A", isolated=True)
    trade = result.trades[0]
    assert trade.exits[0].session == days[3]
    assert trade.exits[0].price == dec(86)
    assert -trade.net_pnl > trade.planned_risk
    assert any(e["reason"] == "sell_locked_at_limit" for e in result.events)


def test_gap_uses_open_and_exact_net_pnl(cfg, days):
    m = market(days[:3], {(days[2], "AA"): (92, 96, 91, 95)})
    result = run(cfg, m, {days[0]: [signal(days[0])]}, "A", isolated=True)
    trade = result.trades[0]
    assert trade.exits[0].reason == "stop_gap"
    assert trade.exits[0].price == 92
    assert trade.net_pnl == -8645
    assert result.equity[-1].equity == cfg.risk.initial_cash - 8645


def test_both_intraday_barriers_stop_first(cfg, days):
    key = days[1], "AA"
    m = market(days[:2], {key: (100, 109, 93, 103)})
    t = run(cfg, m, {days[0]: [signal(days[0], atr=3)]}, "A").trades[0]
    assert t.initial_stop == dec("95.5")
    assert t.final_target == 109
    assert t.exits[0].reason == "stop"
    assert t.exits[0].price == dec("95.5")
    assert t.mfe == 0


def test_trailing_stop_applies_next_session_only(cfg, days):
    m = market(days[:3], {(days[1], "AA"): (100, 109, 98, 105),
                          (days[2], "AA"): (100, 105, 96, 101, 105)})
    t = run(cfg, m, {days[0]: [signal(days[0])]}, "C").trades[0]
    assert len(t.exits) == 1
    assert (t.exits[0].session, t.exits[0].price, t.exits[0].reason) == (days[2], 100, "stop_gap")


def test_split_exit_aggregates_costs_and_counts_one_win(cfg, days):
    m = market(days[:3], {(days[1], "AA"): (100, 107, 97, 107),
                          (days[2], "AA"): (106, 112, 101, 110, 107)})
    result = run(cfg, m, {days[0]: [signal(days[0])]}, "B", isolated=True)
    t = result.trades[0]
    assert [f.shares for f in t.exits] == [1000, 1000]
    assert [f.price for f in t.exits] == [106, 112]
    assert {f.trade_id for f in result.fills} == {t.entry.trade_id}
    assert t.gross_pnl == 18000
    assert t.net_pnl == 16542
    stats = metrics(result, dec(cfg.risk.initial_cash))
    assert stats["trade_count"] == 1
    assert stats["win_rate"] == 1.0


def test_tp1_adjustment_is_next_open_and_time_close_is_explicit(cfg, days):
    cfg.exit.max_sessions = 2
    m = market(days[:3], {(days[1], "AA"): (100, 109, 98, 105),
                          (days[2], "AA"): (105, 108, 104, 105, 105)})
    t = run(cfg, m, {days[0]: [signal(days[0])]}, "B", isolated=True).trades[0]
    assert [(f.phase, f.reason) for f in t.exits] == [("intraday", "tp1"), ("close", "timeout")]
    assert t.next_stop == 100


def test_shared_cash_pool_cannot_spend_intraday_sale_at_open(cfg, days):
    cfg.risk.initial_cash, cfg.risk.max_weight, cfg.risk.risk_fraction = 150_000, 1, 1
    m = market(days[:3], {(days[2], "AA"): (100, 109, 91, 101)}, symbols=("AA", "BB"))
    signals = {days[0]: [signal(days[0])], days[1]: [signal(days[1], "BB")]}
    result = run(cfg, m, signals, "A")
    assert [t.entry.symbol for t in result.trades] == ["AA"]
    assert result.events[0]["reason"] == "size_or_cash_limit"
    assert all(d.cash >= 0 for d in result.equity)
    assert result.trades[0].exits[0].phase == "intraday"


def test_halt_and_missing_are_distinct_and_delay_exit(cfg, days):
    cfg.exit.max_sessions = 2
    m = market(days, {(days[2], "AA"): None, (days[3], "AA"): None},
               status={(days[2], "AA"): "halt"})
    result = run(cfg, m, {days[0]: [signal(days[0])]}, "A")
    assert [e["reason"] for e in result.events] == ["halt", "missing"]
    assert result.equity[2].stale_positions == 1
    assert result.trades[0].exits[0].session == days[4]
    assert result.trades[0].exits[0].reason == "timeout"


def test_action_shares_receivable_and_price_scale(cfg, days):
    action = Action(days[2], "AA", datetime.combine(days[0], datetime.min.time()), dec(49),
                    dec(2), days[4], dec(2), days[2])
    m = market(days, {(days[2], "AA"): (49, 50, 48, 50, 49),
                      (days[3], "AA"): (50, 55, 49, 53, 50),
                      (days[4], "AA"): (53, 54, 52, 53, 53)},
               actions={(days[2], "AA"): action})
    result = run(cfg, m, {days[0]: [signal(days[0])]}, "A", isolated=True)
    trade = result.trades[0]
    assert trade.stop == dec("46.10")
    assert trade.exits[0].price == dec("54.90")
    assert trade.exits[0].shares == 2000
    assert trade.dividends == 2000
    assert trade.gross_pnl == 11800
    assert result.equity[2].receivables == 2000
    assert result.equity[-1].receivables == 0


def test_membership_uses_knowledge_at_signal_and_open(cfg, days):
    membership = Membership("AA", days[0], days[1], datetime.fromisoformat(f"{days[0]}T08:00"),
                            datetime.fromisoformat(f"{days[1]}T22:00"))
    m = market(days, memberships=(membership,))
    assert m.available(datetime.fromisoformat(f"{days[1]}T21:00"), "AA")
    result = run(cfg, m, {days[1]: [signal(days[1])]}, "A")
    assert result.events[0]["reason"] == "ineligible"


def test_undelivered_new_shares_remain_until_delivery(cfg, days):
    cfg.exit.max_sessions = 2
    action = Action(days[2], "AA", datetime.combine(days[0], datetime.min.time()), dec(50),
                    shares_per_old=dec(2), delivery_date=days[4])
    m = market(days, {(days[2], "AA"): (50, 51, 49, 50, 50),
                      (days[3], "AA"): (50, 51, 49, 50, 50),
                      (days[4], "AA"): (50, 51, 49, 50, 50)},
               actions={(days[2], "AA"): action})
    t = run(cfg, m, {days[0]: [signal(days[0])]}, "A", isolated=True).trades[0]
    assert [(fill.session, fill.shares) for fill in t.exits] == [(days[2], 1000), (days[4], 1000)]


def test_fractional_share_action_fails_before_updating_the_account(cfg, days):
    action = Action(days[2], "AA", datetime.combine(days[0], datetime.min.time()), dec(100),
                    shares_per_old=dec("1.0004"), delivery_date=days[2])
    exe = Executor(cfg, market(days, actions={(days[2], "AA"): action}), "A", isolated=True)
    exe.step(days[0], [])
    exe.step(days[1], [signal(days[0])])
    cash_before = exe.cash
    with pytest.raises(ValueError, match="fractional shares"):
        exe.step(days[2], [])
    assert exe.cash == cash_before
    assert exe.positions["AA"].remaining == 1000
    assert exe.previous == days[1]
