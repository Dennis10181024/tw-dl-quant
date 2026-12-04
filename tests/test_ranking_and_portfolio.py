from dataclasses import asdict, replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from conftest import bar, market
from ml_dataset.ranking_dataset import EMBARGO, build_panel, percentile_rank, walk_forward
from models.rankers import CausalBlock, GRURankerNet, TCNRankerNet, fit_sequence_scaler, ranking_loss
from portfolio.topk_vol_managed import (PortfolioExecutor, Rules, TradePlan, catastrophe_stop, gross_exposure,
                                        inverse_vol_weights, label_opens, rebalance_targets, replay, volatility_target)
from twquant.market import Action, Flow, Market, ZERO, dec, price_on_tick


def weekdays(start, count):
    days = []
    while len(days) < count:
        if start.weekday() < 5:
            days.append(start)
        start += timedelta(days=1)
    return tuple(days)


def trending_market():
    days = weekdays(date(2018, 1, 2), 310)
    symbols = ("AA", "BB", "CC")
    bars, flows, index = {}, {}, {}
    for i, day in enumerate(days):
        index[day] = (dec(10000 + i * 11 + (i % 11) * 13), datetime.combine(day, time(17)))
        for j, symbol in enumerate(symbols):
            close = price_on_tick(dec(90) + dec(i * (j + 1)) / 10 + dec(i % (j + 3)) / 5)
            bars[day, symbol] = bar(day, close, price_on_tick(close + 1), price_on_tick(close - 1),
                                    close, close, exempt=True)
            flows[day, symbol] = Flow(i * (j + 1), 10, 5, datetime.combine(day, time(20)))
    return Market(days, symbols, bars, flows, index)


def test_future_perturbation_changes_no_past_features_ranks_or_orders(cfg):
    original = trending_market()
    i = 275
    t = original.calendar[i]
    future = original.calendar[i + 1]
    future_bar = original.bars[future, "AA"]
    changed_bars = original.bars | {(future, "AA"): replace(future_bar, close=future_bar.close + dec("0.5"))}
    changed_flows = original.flows | {(future, "AA"): Flow(10**9, 10**9, 10**9, datetime.combine(future, time(20)))}
    changed_index = original.index | {future: (dec(8000), datetime.combine(future, time(17)))}
    action = Action(future, "AA", datetime.combine(t, time(15)), future_bar.reference,
                    cash_per_old=dec(1), pay_date=original.calendar[i + 10])
    changed = replace(original, bars=changed_bars, flows=changed_flows, index=changed_index,
                      actions={(future, "AA"): action})
    x, other = build_panel(cfg, original), build_panel(cfg, changed)
    np.testing.assert_array_equal(x.sequence_daily[:i + 1], other.sequence_daily[:i + 1])
    for j in range(i - 40, i + 1):
        mask = x.eligible_features(j)
        np.testing.assert_array_equal(mask, other.eligible_features(j))
        for a, b in zip(x.features(j, mask), other.features(j, mask), strict=True):
            np.testing.assert_array_equal(a, b)
    np.testing.assert_array_equal(x.momentum[:i + 1], other.momentum[:i + 1])
    assert x.tabular[i + 1, 0, 2] != other.tabular[i + 1, 0, 2]
    assert volatility_target(x) == volatility_target(other)
    scores = {"AA": 3.0, "BB": 2.0, "CC": 1.0}
    rules = Rules(k=2, exit_rank=3, rebalance_days=5)
    start, end = original.calendar[i - 5], original.calendar[i + 2]
    _, left = replay(cfg, original, x, lambda _: scores, "test", start, end, rules)
    _, right = replay(cfg, changed, other, lambda _: scores, "test", start, end, rules)
    outcome_fields = {"status", "attempts", "execution_date", "last_execution_date", "actual_cost", "executed_shares"}
    def frozen(rows):
        return [{k: v for k, v in asdict(p).items() if k not in outcome_fields}
                for p in rows if p.signal_date <= t]
    assert frozen(left) and frozen(left) == frozen(right)
    assert all(p.execution_date > p.signal_date for p in left if p.execution_date)


def test_purged_annual_folds_and_scaler_ignore_val_rows():
    days = weekdays(date(2015, 1, 1), 2347)
    signal = np.arange(0, len(days), 5)
    target = signal + 21
    y = np.where(target < len(days), 0.6, np.nan)
    target = np.where(np.isfinite(y), target, -1)
    folds = walk_forward(days, signal, target, y)
    for fold in folds:
        start, end = (days.index(date.fromisoformat(fold[key])) for key in ("validation_start", "validation_end"))
        train, val, infer = (np.asarray(fold[k]) for k in ("train", "validation", "predict"))
        assert train.size and val.size
        assert np.all(target[train] < start - EMBARGO)
        assert set(train) == set(np.flatnonzero((target >= 0) & (target < start - EMBARGO)))
        assert set(train).isdisjoint(infer)
        assert np.all(signal[infer] >= start) and np.all(signal[infer] <= end)
        assert np.all(target[val] <= end)
    train = folds[0]["train"]
    sequence = np.arange(len(signal) * 20 * 12, dtype=float).reshape(len(signal), 20, 12)
    sequence[train[0], 0, 1] = np.nan
    modified = sequence.copy()
    modified[folds[0]["predict"]] = np.inf
    np.testing.assert_array_equal(fit_sequence_scaler(sequence, train), fit_sequence_scaler(modified, train))
    np.testing.assert_array_equal(percentile_rank(np.array([1., np.nan, 2., 2.])), [0., np.nan, 0.75, 0.75])


def test_buffer_and_inverse_volatility(cfg, days):
    names = tuple(f"{i:02d}" for i in range(1, 21))
    executor = PortfolioExecutor(cfg, market(days, symbols=names))
    executor.positions = {s: SimpleNamespace(pending=None) for s in ("12", "17", "04", "05")}
    p = SimpleNamespace(symbols=names, tradable=np.ones((1, 20), dtype=bool), close=np.full((1, 20), 101.),
                        sma100=np.full((1, 20), 100.), vol20=np.full((1, 20), 0.20))
    p.close[0, 3] = 99
    p.tradable[0, 4] = False
    scores = {s: 30 - int(s) for s in names}
    ranks, exits, weights = rebalance_targets(executor, p, 0, scores, 0.95)
    assert ranks["12"] == 12 and "12" in weights
    assert exits == {"17": "rank_buffer", "04": "below_sma100", "05": "untradable"}
    assert len(weights) == 8 and sum(weights.values()) == pytest.approx(0.95)
    capped = inverse_vol_weights({"A": 0.03, "B": 0.20, "C": 0.40, "D": 0.50}, 0.60, 0.20)
    assert capped["A"] == 0.20 and sum(capped.values()) == pytest.approx(0.60)
    assert capped["B"] >= capped["C"] > capped["D"]
    assert sum(inverse_vol_weights({"A": 0.15}, 0.95, 0.20).values()) == 0.20
    assert gross_exposure(0.15, 0.30, 101, 100) == pytest.approx(0.475)
    assert gross_exposure(0.15, 0.90, 100, 100) == pytest.approx(0.059375)


def _plan(symbol, t, next_open, side):
    return TradePlan(symbol, t, next_open, 1., 1, 0.95 if side == "buy" else 0., None,
                     "test_exit" if side == "exit" else "test_entry", side, ZERO, "test",
                     dec(105000) if side == "buy" else ZERO)


def test_rotation_does_not_spend_unsettled_sale_credit(cfg, days):
    from portfolio.ranking_audit import with_slippage

    cfg = replace(cfg, risk=SimpleNamespace(**(vars(cfg.risk) | {"initial_cash": 110000})))
    executor = PortfolioExecutor(with_slippage(cfg, 10), market(days, symbols=("AA", "BB")), Rules(k=1))
    executor.step(days[0], [])
    executor.submit(_plan("AA", days[0], days[1], "buy"))
    executor.step(days[1], [])
    executor.submit(_plan("AA", days[1], days[2], "exit"))
    replacement = _plan("BB", days[1], days[2], "buy")
    executor.submit(replacement)
    for day in days[2:]:
        executor.step(day, [])
    assert [(f.session, f.side, f.symbol) for f in executor.result.fills] == [
        (days[1], "buy", "AA"), (days[2], "sell", "AA"), (days[4], "buy", "BB")]
    assert replacement.execution_date == days[4] and replacement.attempts == 3
    assert executor.result.equity[2].pending_credit_t2 > 0
    assert executor.result.equity[3].pending_credit_t1 > 0
    assert all(row.buying_power >= 0 for row in executor.result.equity)


def test_resize_fills_share_the_complete_position_trade_id(cfg, days):
    executor = PortfolioExecutor(cfg, market(days), Rules(k=1))
    executor.step(days[0], [])
    specs = (("buy", 105000), ("buy", 210000), ("trim", 100000), ("exit", 0))
    for i, (side, notional) in enumerate(specs):
        executor.submit(replace(_plan("AA", days[i], days[i + 1], side), target_notional=dec(notional)))
        executor.step(days[i + 1], [])
    fills = executor.result.fills
    trade, = executor.result.trades
    assert [f.side for f in fills] == ["buy", "buy", "sell", "sell"]
    assert {f.trade_id for f in fills} == {trade.entry.trade_id}
    assert trade.remaining == 0 and trade.gross_pnl == ZERO
    assert trade.net_pnl == -sum(f.cost for f in fills)
    assert executor.result.equity[-1].equity - dec(cfg.risk.initial_cash) == trade.net_pnl


def test_catastrophe_close_triggers_next_tradable_open(cfg):
    original = trending_market()
    days = original.calendar
    first, drop = 270, 276
    bars = original.bars.copy()
    for i, close in enumerate([117, 118, 118, 118, 110, 103, 96], first):
        bars[days[i], "AA"] = bar(days[i], close, close + 1, close - 1, close, exempt=True)
    del bars[days[drop + 1], "AA"]
    m = replace(original, bars=bars, status={(days[drop + 1], "AA"): "halt"})
    panel = build_panel(cfg, m)
    rules = Rules(k=1, rebalance_days=20)
    result, plans = replay(cfg, m, panel, lambda _: {"AA": 1.0}, "test", days[first], days[drop + 4], rules)
    stop = [p for p in plans if p.exit_rule == "catastrophe_trailing"]
    assert len(stop) == 1 and stop[0].signal_date == days[drop]
    assert stop[0].planned_execution_date == days[drop + 1]
    assert stop[0].execution_date == days[drop + 2]
    assert result.fills[-1].phase == "open" and result.fills[-1].side == "sell"
    assert catastrophe_stop(100, 90, 9) == pytest.approx(60)


def test_label_opens_obey_opening_locks(cfg):
    days = weekdays(date(2023, 7, 3), 25)
    moves = {(days[1], "BB"): (110, 110, 110, 110), (days[21], "CC"): (90, 90, 90, 90)}
    m = market(days, moves, symbols=("AA", "BB", "CC"))
    panel = build_panel(cfg, m)
    assert label_opens(cfg, m, panel, 0, 21, [0, 1, 2]) == {0}


def test_panel_rejects_holdout_calendar(cfg):
    m = market((date(2023, 12, 29), date(2024, 1, 2)))
    with pytest.raises(ValueError, match="development range"):
        build_panel(cfg, m)


@pytest.mark.parametrize("architecture", [TCNRankerNet, GRURankerNet])
def test_ranker_cuda_date_grouped_forward_backward(architecture):
    if not torch.cuda.is_available():
        pytest.skip("Requires CUDA")
    net = architecture().cuda().train()
    seq = torch.randn(8, 20, 12, device="cuda")
    tab = torch.randn(8, 14, device="cuda")
    mask = torch.tensor([[True, True, True, False], [True, True, False, False]], device="cuda")
    rank = torch.tensor([[0., 1., 0.5, 0.], [0., 1., 0., 0.]], device="cuda")
    scores = net(seq, tab).reshape(2, 4)
    scores.retain_grad()
    loss = ranking_loss(scores, rank, mask)
    assert torch.isfinite(loss)
    loss.backward()
    assert torch.count_nonzero(scores.grad[~mask]) == 0
    assert all(p.grad is not None and torch.isfinite(p.grad).all() for p in net.parameters())
    assert any(torch.count_nonzero(p.grad) for p in net.parameters())


def test_tcn_block_has_no_right_context():
    block = CausalBlock(12, 32, 4).eval()
    x = torch.randn(2, 12, 20)
    edited = x.clone()
    edited[..., 15:] += 100
    with torch.no_grad():
        torch.testing.assert_close(block(x)[..., :15], block(edited)[..., :15], rtol=0, atol=0)
