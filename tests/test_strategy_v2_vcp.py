from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest

from conftest import market
from strategies.momentum_vcp import CloseIndicators, MomentumExit, build_vcp_inputs, split_lots
from twquant.analytics import metrics
from twquant.engine import Executor, Signal, run
from twquant.market import Action, Bar, Flow, Market, dec, price_on_tick


def sessions(length):
    d = date(2023, 1, 3)
    result = []
    while len(result) < length:
        if d.weekday() < 5:
            result.append(d)
        d += timedelta(days=1)
    return tuple(result)


def signal(day, atr=2, low=96):
    return Signal("AA", datetime.combine(day, time(21, 30)), dec(atr), dec(300_000_000),
                  "test_vcp", setup_low=dec(low))


@pytest.mark.parametrize("lots,split", [
    (1, (0, 0, 1)), (2, (1, 0, 1)), (3, (1, 1, 1)), (4, (1, 1, 2)), (6, (2, 2, 2)),
])
def test_b2_whole_lot_plans_and_logged_fallbacks(cfg, lots, split):
    days = sessions(2)
    policy = MomentumExit("B2", {})
    executor = Executor(cfg, market(days), "B2", policy=policy, isolated=True, reference_lots=lots)
    executor.step(days[0], [])
    executor.step(days[1], [signal(days[0])])
    trade = executor.result.trades[0]
    assert split_lots(lots) == split
    assert trade.tp1_shares == split[0] * 1000
    assert trade.exit_state.tp2_shares == split[1] * 1000
    assert trade.exit_state.c2 == (lots == 1)
    assert trade.target1 == (108 if lots >= 2 else None)
    assert trade.target2 == (112 if lots >= 3 else None)
    assert [e["reason"] for e in executor.result.events] == (
        ["b2_one_lot_c2_fallback"] if lots == 1 else ["b2_two_lot_tp1_runner"] if lots == 2 else []
    )


def test_v2_risk_floor_cap_and_corporate_action_entry_scale(cfg):
    days = sessions(2)
    policy = MomentumExit("A2", {})
    assert policy.entry_levels(signal(days[0], atr=1, low=98), dec(100), dec(1)) is None
    minimum = policy.entry_levels(signal(days[0], atr=1.5, low=99), dec(100), dec(1))
    assert (minimum.stop, minimum.risk_unit, minimum.second_target) == (97, 3, 109)
    capped = policy.entry_levels(signal(days[0], atr=6, low=80), dec(100), dec(1))
    assert (capped.stop, capped.risk_unit, capped.second_target) == (92, 8, 124)
    assert policy.risk_with_cost_buffer(dec(100), capped.risk_unit) == dec("8.6")
    event = Action(days[1], "AA", datetime.combine(days[0], time(10)), dec(50),
                   shares_per_old=dec(2), delivery_date=days[1], kind="split")
    m = market(days, {(days[1], "AA"): (50, 51, 49, 50, 50)}, actions={(days[1], "AA"): event})
    trade = run(cfg, m, {days[0]: [signal(days[0])]}, "A2", policy=policy).trades[0]
    assert (trade.entry.price, trade.initial_stop, trade.risk_unit, trade.final_target) == (50, 48, 2, 56)
    assert trade.planned_risk <= dec(cfg.risk.initial_cash) * dec(cfg.risk.risk_fraction)


def test_b2_executes_two_partials_and_holds_uncapped_runner_until_chandelier(cfg):
    d = sessions(6)
    moves = [(100, 101, 99, 100, 100), (100, 105, 99, 105, 100),
             (106, 109, 104, 108, 105), (110, 113, 108, 112, 108),
             (120, 123, 119, 122, 112), (114, 119, 113, 116, 122)]
    m = market(d, {(day, "AA"): row for day, row in zip(d, moves)})
    policy = MomentumExit("B2", {(day, "AA"): CloseIndicators(dec(2), dec(95)) for day in d})
    exe = Executor(cfg, m, "B2", isolated=True, reference_lots=3, policy=policy)
    for i, day in enumerate(d):
        exe.step(day, [signal(d[0])] if i == 1 else [])
        if i == 2:
            assert exe.positions["AA"].stop == 101
            assert exe.positions["AA"].remaining == 2000
        if i == 4:
            trade = exe.positions["AA"]
            assert trade.remaining == 1000
            assert trade.target2 is None and trade.next_stop == 117
    trade = exe.result.trades[0]
    assert [(f.reason, f.price, f.shares, f.session) for f in trade.exits] == [
        ("tp1", 108, 1000, d[2]), ("tp2", 112, 1000, d[3]), ("trailing_stop_gap", 114, 1000, d[5]),
    ]
    assert len({f.trade_id for f in exe.result.fills}) == 1
    assert trade.net_pnl == sum(f.cash_change for f in exe.result.fills)
    assert metrics(exe.result, dec(cfg.risk.initial_cash))["trade_count"] == 1
    assert metrics(exe.result, dec(cfg.risk.initial_cash))["win_rate"] == 1


@pytest.mark.parametrize("low,reasons", [(95, ["stop"]), (100, ["tp1", "breakeven_stop"])])
def test_b2_conservative_intraday_priority_before_later_take_profit(cfg, low, reasons):
    days = sessions(3)
    m = market(days, {(days[1], "AA"): (100, 105, 98, 105, 100),
                      (days[2], "AA"): (105, 113, low, 110, 105)})
    executor = Executor(cfg, m, "B2", isolated=True, reference_lots=3, policy=MomentumExit("B2", {}))
    for i, d in enumerate(days):
        executor.step(d, [signal(days[0])] if i == 1 else [])
    trade = executor.result.trades[0]
    assert [f.reason for f in trade.exits] == reasons
    assert trade.exits[-1].price == (96 if low == 95 else 101)


@pytest.mark.parametrize("mode", ["A2", "B2", "C2"])
def test_stale_at_day_15_closes_at_the_following_open(cfg, mode):
    d = sessions(17)
    m = market(d, {(day, "AA"): (100, 102, 98, 101, 100) for day in d}
               | {(d[16], "AA"): (99, 102, 98, 100, 101)})
    result = run(cfg, m, {d[0]: [signal(d[0])]}, mode, policy=MomentumExit(mode, {}),
                 isolated=True)
    t = result.trades[0]
    assert [(f.reason, f.session, f.phase, f.price) for f in t.exits] == [
        ("stale_exit", d[16], "open", 99),
    ]


def test_c2_activates_at_1_5r_and_uses_current_high_only_next_session(cfg):
    d = sessions(4)
    m = market(d, {(d[1], "AA"): (100, 103, 98, 102, 100),
                   (d[2], "AA"): (106, 111, 102, 109, 102),
                   (d[3], "AA"): (107, 112, 103, 106, 109)})
    policy = MomentumExit("C2", {(d[2], "AA"): CloseIndicators(dec(1), dec(90))})
    exe = Executor(cfg, m, "C2", policy=policy, isolated=True)
    for i, day in enumerate(d):
        exe.step(day, [signal(d[0])] if i == 1 else [])
        if i == 2:
            trade = exe.positions["AA"]
            assert trade.stop == 101 and trade.next_stop == 108
            assert not trade.exits
    assert exe.result.trades[0].exits[-1].reason == "trailing_stop_gap"
    assert exe.result.trades[0].exits[-1].price == 107


def test_b2_runner_ema_close_schedules_next_open(cfg):
    d = sessions(4)
    m = market(d, {(d[1], "AA"): (100, 105, 99, 105, 100),
                   (d[2], "AA"): (106, 113, 103, 108, 105),
                   (d[3], "AA"): (107, 111, 105, 107, 108)})
    policy = MomentumExit("B2", {(d[2], "AA"): CloseIndicators(dec(3), dec(109))})
    exe = Executor(cfg, m, "B2", policy=policy, isolated=True, reference_lots=3)
    for i, day in enumerate(d):
        exe.step(day, [signal(d[0])] if i == 1 else [])
    assert [(f.reason, f.session) for f in exe.result.trades[0].exits] == [
        ("tp1", d[2]), ("tp2", d[2]), ("ema_exit", d[3]),
    ]


def synthetic_breakout(cfg):
    d = sessions(245)
    breakout = d[200]
    symbols = ("AA", "BB", "CC")
    bars, flows = {}, {}
    for symbol, slope in zip(symbols, ("0.10", "0.06", "0.04")):
        reference = dec(39)
        for i, day in enumerate(d):
            center = dec(39) + i * dec(slope)
            close = price_on_tick(center + (dec("0.50") if day == breakout else 0))
            span = dec("0.90" if i < 174 else "0.16")
            high, low = price_on_tick(close + span, up=True), price_on_tick(close - span)
            volume = 24_000_000 if day == breakout else 8_000_000
            bars[day, symbol] = Bar(close, high, low, close, volume, close * volume, reference,
                                    available_at=datetime.combine(day, cfg.data.price_ready))
            flows[day, symbol] = Flow(1000, 100, -1, datetime.combine(day, cfg.data.institutional_ready))
            reference = close
    return Market(d, symbols, bars, flows,
                  index={day: (dec(20000-i), datetime.combine(day, cfg.data.index_ready))
                         for i, day in enumerate(d)},
                  benchmark={day: dec(20000+i) for i, day in enumerate(d)}), breakout


def test_v2_future_perturbation_has_exactly_zero_effect_on_signals_rs_and_indicators(cfg):
    m, cutoff = synthetic_breakout(cfg)
    spec = dict(min_price=15, min_turnover_20=100_000_000, max_active=44)
    before = build_vcp_inputs(cfg, m, spec)
    assert before.ranks[cutoff, "AA"][:2] == (1, 3)
    assert any(s.symbol == "AA" for s in before.signals[cutoff])
    changed_bars = {}
    for key, bar in m.bars.items():
        if key[0] <= cutoff:
            changed_bars[key] = bar
            continue
        opening, high, low, close = (price_on_tick(p * dec("1.8")) for p in
                                     (bar.open, bar.high, bar.low, bar.close))
        changed_bars[key] = replace(bar, open=opening, high=high, low=low, close=close,
                                    volume=bar.volume * 7, turnover=bar.turnover * 30, limit_exempt=True)
    perturbed = replace(m, bars=changed_bars,
                        flows={k: replace(f, foreign=-f.foreign, trust=-f.trust, dealer=-f.dealer)
                               if k[0] > cutoff else f for k, f in m.flows.items()},
                        benchmark={d: p / 10 if d > cutoff else p for d, p in m.benchmark.items()})
    after = build_vcp_inputs(cfg, perturbed, spec)
    past_ranks = {key: r for key, r in before.ranks.items() if key[0] <= cutoff}
    assert past_ranks == {key: r for key, r in after.ranks.items() if key[0] <= cutoff}
    assert max(abs(r[2] - after.ranks[key][2]) for key, r in past_ranks.items()) == 0.0
    assert {key: r for key, r in before.close_indicators.items() if key[0] <= cutoff} == {
        key: r for key, r in after.close_indicators.items() if key[0] <= cutoff
    }
    assert {day: s for day, s in before.signals.items() if day <= cutoff} == {
        day: s for day, s in after.signals.items() if day <= cutoff
    }


def test_v2_optional_institutional_window_uses_no_implicit_zero(cfg):
    m, d = synthetic_breakout(cfg)
    spec = dict(min_price=15, min_turnover_20=100_000_000, max_active=44)
    key = d, "AA"
    distributor = replace(m.flows[key], foreign=-100_000)
    denied = build_vcp_inputs(cfg, replace(m, flows=m.flows | {key: distributor}), spec)
    assert all(s.symbol != "AA" for s in denied.signals.get(d, []))
    late = replace(distributor, available_at=datetime.combine(d, time(22)))
    unknown = build_vcp_inputs(cfg, replace(m, flows=m.flows | {key: late}), spec)
    assert any(s.symbol == "AA" for s in unknown.signals[d])
    assert unknown.institutional_unknown == 1
