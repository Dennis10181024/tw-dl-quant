from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data_collector.v3_macro_etf import ETFBar, pc_html
from portfolio.v3_data import execution_bars
from portfolio.v3_odd_lot_engine import (
    CORE, INVERSE, ENSEMBLE, OddLotExecutor, close_stop, odd_config, scores_by_date,
)
from portfolio.v3_regime import MarketClose, Regime, market_states, transition
from twquant.config import load_config
from twquant.market import Action, Bar, Market, ZERO, dec


def state(day, regime=Regime.RED, *, vix=30., taiex=100., sma20=105.):
    return MarketClose(day, taiex, sma20, 110., True, vix, .96, .4, 70., 70., .2, .9, "TAIFEX", regime, 0)


def bar(price, symbol, reference=None):
    p = dec(price)
    b = ETFBar if symbol in {CORE, INVERSE} else Bar
    return b(p, p, p, p, 1_000, p * 1_000, dec(reference if reference is not None else price),
             opening_time=time(9, 10))


def executor(days, price_rows, actions=(), *, capital=10_000, discount=.6, minimum=1, mode="V3-C"):
    bars = {(day, symbol): bar(price, symbol, reference) for day, symbol, price, reference in price_rows}
    market = Market(tuple(days), tuple(sorted({s for _, s in bars})), bars,
                    actions={(a.session, a.symbol): a for a in actions})
    cfg = load_config(Path("configs/phase1.toml"))
    return OddLotExecutor(odd_config(cfg, days[-1], capital, minimum=minimum, discount=discount),
                          market, bars.copy(), mode=mode)


def enter(account, day, symbol, shares):
    account.step(day, [])
    account.buy(account.quote(f"{day}-{symbol}", symbol, day, "open", "buy", shares,
                              account.market.bars[day, symbol].open, "fixture"), day, ENSEMBLE)


@pytest.mark.parametrize(
    "symbol,old,ref,units,ratio,remaining,credit",
    [(CORE, "188.65", "47.16", 11, dec(4), 44, ZERO),
     (INVERSE, "3.28", "22.96", 1000, dec(1) / 7, 142, dec(19)),
     (INVERSE, "3.28", "22.96", 14, dec(1) / 7, 2, ZERO),
     (INVERSE, "3.28", "22.96", 6, dec(1) / 7, 0, dec(19))],
)
def test_etf_splits_exact_units_pricing_and_cash_in_lieu(symbol, old, ref, units, ratio, remaining, credit):
    before, resumed, pay = ((date(2024, 12, 3), date(2024, 12, 11), date(2024, 12, 20)) if symbol == INVERSE
                            else (date(2025, 6, 10), date(2025, 6, 18), date(2025, 6, 20)))
    action = Action(resumed, symbol, datetime.combine(resumed - timedelta(days=1), time(18)), dec(ref), shares_per_old=ratio,
                    delivery_date=resumed, kind="v3_reverse_split" if symbol == INVERSE else "split",
                    fractional_price=dec("22.71") if symbol == INVERSE else None,
                    fractional_pay_date=pay if symbol == INVERSE else None)
    account = executor([before, resumed, pay],
                       [(before, symbol, old, old), (resumed, symbol, ref, ref), (pay, symbol, ref, ref)], [action])
    enter(account, before, symbol, units)
    account.peaks[symbol] = dec(old)
    account.step(resumed, [])
    assert account.result.trades[0].remaining == remaining
    assert account.result.equity[-1].receivables == credit
    if remaining:
        assert account.peaks[symbol].quantize(dec(".01")) == dec(ref)
    else:
        assert account.result.trades[0].exits[0].gross == credit
        assert symbol not in account.positions
    account.step(pay, [])
    assert account.result.equity[-1].receivables == ZERO
    assert account.settlement.settled == dec(10_000) + account.result.trades[0].entry.cash_change + credit


def test_etf_tick_and_sell_tax_and_discounted_fee_floor():
    day = date(2025, 6, 18)
    account = executor([day], [(day, CORE, "47.16", "47.16"), (day, "2330", "100", "100")])
    def quote(symbol, shares, side):
        return account.quote("t", symbol, day, "open", side, shares, dec(100), "fixture")
    assert quote(CORE, 1, "buy").fee == 1
    assert quote(CORE, 100, "sell").tax == 10
    assert quote("2330", 100, "sell").tax == 30
    assert quote("2330", 100, "sell").fee == 8
    assert quote("2330", 100, "sell").impact == 25
    assert quote(CORE, 100, "buy").tax == 0
    expensive = executor([day], [(day, CORE, "47.16", "47.16")], minimum=20)
    assert expensive.quote("t", CORE, day, "open", "buy", 1, dec("47.16"), "fixture").fee == 20
    assert account.market.bars[day, CORE].bounds(day) == (dec("42.45"), dec("51.85"))


def test_market_state_ignores_future_changes_to_option_inputs_and_price():
    days = tuple(date(2020, 1, 1) + timedelta(days=i) for i in range(340))
    prices = {day: 100. + i / 10 for i, day in enumerate(days)}
    macro = {day: {"vix": 20. + (i % 13), "pc_oi_ratio": 65. + (i % 17)} for i, day in enumerate(days)}
    baseline = market_states(prices, macro)
    after = 270
    for day in days[after+1:]:
        prices[day] *= 4.
        macro[day] = {"vix": 500., "pc_oi_ratio": 2.}
    changed = market_states(prices, macro)
    for day in days[:after+1]:
        a, b = baseline[day], changed[day]
        assert (a.regime, a.source, a.cooldown) == (b.regime, b.source, b.cooldown)
        np.testing.assert_allclose([a.vix_pct, a.pc_pct, a.sma200], [b.vix_pct, b.pc_pct, b.sma200], rtol=0, atol=0)
    macro.pop(days[after])
    assert market_states(prices, macro)[days[after]].source == "TAIEX_RV20"


@pytest.mark.parametrize("starting", [Regime.YELLOW, Regime.RED])
def test_hysteresis_requires_five_consecutive_quiet_days(starting):
    prior, streak = starting, 0
    for _ in range(4):
        prior, streak = transition(prior, streak, bear=False, risk_pct=.74, caution=False)
    assert (prior, streak) == (starting, 4)
    assert transition(prior, streak, bear=False, risk_pct=.75, caution=False) == (starting, 0)
    assert transition(prior, streak, bear=False, risk_pct=.74, caution=False) == (Regime.GREEN, 0)
    assert transition(Regime.GREEN, 0, bear=False, risk_pct=.95, caution=False) == (Regime.RED, 0)


def test_inverse_peak_stop_executes_only_next_session_and_stays_closed_in_same_red():
    first = date(2025, 11, 10)
    days = [first + timedelta(days=i) for i in range(3)]
    account = executor(days, [(days[0], INVERSE, "30", "30"), (days[1], INVERSE, "27.50", "30"),
                              (days[2], INVERSE, "27.25", "27.50")])
    enter(account, first, INVERSE, 20)
    account.after_close(first, state(first), None, {}, rebalance=False)
    account.step(days[1], [])
    account.after_close(days[1], state(days[1]), None, {}, rebalance=False)
    assert len(account.result.fills) == 1
    assert account.positions[INVERSE].pending == "inverse_peak_stop"
    account.step(days[2], [])
    account.after_close(days[2], state(days[2]), None, {}, rebalance=False)
    exit_ = account.result.fills[-1]
    assert (exit_.session, exit_.shares, exit_.price, exit_.reason) == (days[2], 20, dec("27.25"), "inverse_peak_stop")
    assert INVERSE not in account.targets


def test_inverse_exit_stays_pending_while_limit_down_is_locked():
    first = date(2025, 11, 10)
    days = [first + timedelta(days=i) for i in range(4)]
    account = executor(days, [(first, INVERSE, "30", "30"), (days[1], INVERSE, "27.55", "30"),
                              (days[2], INVERSE, "24.80", "27.55"), (days[3], INVERSE, "25.10", "24.80")])
    enter(account, first, INVERSE, 20)
    account.after_close(first, state(first), None, {}, rebalance=False)
    account.step(days[1], [])
    account.after_close(days[1], state(days[1]), None, {}, rebalance=False)
    account.step(days[2], [])
    assert account.positions[INVERSE].pending == "inverse_peak_stop"
    assert account.result.events[-1]["reason"] == "sell_locked_at_limit"
    account.step(days[3], [])
    assert account.result.fills[-1].session == days[3]


def test_split_orders_are_999_ticket_max_and_t2_delays_switch():
    first = date(2025, 11, 10)
    days = [first + timedelta(days=i) for i in range(5)]
    account = executor(days, [(d, s, "10", "10") for d in days for s in (CORE, INVERSE)],
                       capital=100_000)
    account.step(first, [])
    account._target(first, CORE, dec(99_900), "beta")
    account.step(days[1], [])
    assert account.positions[CORE].remaining > 999
    assert max(f.shares for f in account.result.fills) == 999
    account._exit(days[1], CORE, "regime_exit")
    account._target(days[1], INVERSE, dec(60_000), "red_hedge")
    account.step(days[2], [])
    assert INVERSE not in account.positions and account.result.equity[-1].pending_credit_t2 > 0
    account.step(days[3], [])
    assert INVERSE not in account.positions
    account.step(days[4], [])
    assert account.positions[INVERSE].remaining > 0


def test_ensemble_is_mean_rank_and_rejects_duplicates():
    sample = pd.DataFrame({"signal_date": [date(2025, 1, 2)] * 3, "symbol": ["A", "B", "C"],
                           "ML1_v25": [1, 2, 3], "DL1_v25": [10, 9, 8], "DL2_v25": [1, 3, 2]})
    day = sample.iloc[0].signal_date
    assert scores_by_date(sample)[ENSEMBLE][day] == pytest.approx({"A": 5/9, "B": 7/9, "C": 2/3})
    with pytest.raises(ValueError, match="Duplicated"):
        scores_by_date(pd.concat([sample, sample]))


def test_atr_stop_price_is_in_raw_stock_ticks():
    assert close_stop(dec(700), dec(690), dec(20)) == dec(574)


def test_pd_market_preserves_explicit_before_launch_session_clock():
    day = date(2019, 1, 2)
    account = executor([day], [(day, "2330", "225", "225")])
    data = pd.DataFrame([dict(session=day, symbol="2330", open="223", high="223", low="223",
                              close="223", volume=40, turnover="8920")])
    bars, invalid = execution_bars(account.market, data)
    assert not invalid and bars[day, "2330"].opening_time == time(14, 30)


def test_pc_history_uses_open_interest_not_volume_ratio():
    raw = ("<table><tr><td>2025/1/2</td><td>200</td><td>100</td><td>200.0</td>"
           "<td>900</td><td>1000</td><td>90.0</td></tr></table>").encode()
    assert pc_html(raw, date(2025, 1, 1), date(2025, 1, 3)) == {date(2025, 1, 2): 90.0}
    with pytest.raises(ValueError, match="requested P/C interval"):
        pc_html(raw, date(2025, 2, 1), date(2025, 2, 3))


def test_next_open_price_decline_cannot_increase_close_planned_units():
    first, next_day = date(2025, 11, 10), date(2025, 11, 11)
    account = executor([first, next_day], [(first, "2330", "2000", "2000"),
                                           (next_day, "2330", "1850", "2000")])
    account.step(first, [])
    account._target(first, "2330", dec(3900), "stock_target")
    assert account.targets["2330"].shares == 1
    account.step(next_day, [])
    assert account.positions["2330"].remaining == 1


def test_no_odd_print_keeps_cash_even_with_regular_bar():
    first, next_day = date(2025, 11, 10), date(2025, 11, 11)
    account = executor([first, next_day], [(first, "2330", "2000", "2000"),
                                           (next_day, "2330", "2010", "2000")])
    del account.execution_prices[next_day, "2330"]
    account.step(first, [])
    account._target(first, "2330", dec(3500), "stock_target")
    account.step(next_day, [])
    assert not account.result.fills
    assert account.result.events[-1]["reason"] == "odd_lot_bar_unavailable"


def test_stock_fractional_entitlement_is_not_settled_until_payment_is_known():
    first, ex, delivery = date(2021, 9, 3), date(2021, 9, 6), date(2021, 10, 29)
    action = Action(ex, "2881", datetime(2021, 9, 3, 18), dec("77.10"), shares_per_old=dec("1.10"),
                    delivery_date=delivery, kind="stock_dividend", fractional_price=dec(10),
                    fractional_round_down=True)
    account = executor([first, ex, delivery],
                       [(first, "2881", "84.80", "84.80"), (ex, "2881", "77.10", "77.10"),
                        (delivery, "2881", "77.10", "77.10")], [action])
    enter(account, first, "2881", 13)
    account.step(ex, [])
    assert account.positions["2881"].remaining == 14
    assert account.positions["2881"].locked_shares == 1
    assert account.result.equity[-1].undated_receivables == dec(3)
    account.step(delivery, [])
    assert account.positions["2881"].locked_shares == 0
    assert account.settlement.buying_power == dec(10_000) + account.result.trades[0].entry.cash_change
