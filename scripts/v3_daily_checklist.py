"""Preview a manual V3.2 paper order list and the actual account's T+2 cash."""

import argparse
from bisect import bisect_right
from datetime import date
import json
from math import isfinite
from pathlib import Path

from data_collector.v32_universe import ARTIFACTS
from ml_dataset.ranking_dataset_v32 import load_bundle_v32
from models.train_v32 import UniverseGate, require_universe
from portfolio.topk_vol_managed import smooth_scores
from portfolio.v3_odd_lot_engine import MAX_TICKET
from portfolio.v32_evaluation import authenticated_scores, daily_scores, market_inputs, market_with_core, stock_input
from portfolio.v32_portfolio import (
    ALPHA, CATHAY_DISCOUNT, CATHAY_MINIMUM, CORE, ENSEMBLE, MODES, Regime, V32Executor,
    catastrophe_stop, cathay_config, scheduled_rebalance, slow_bear,
)
from twquant.market import ZERO, dec
from twquant.settlement import Settlement


def affordable(executor, day, symbol, close, wanted, power):
    shares = 0
    while shares < wanted:
        low, high = 0, min(MAX_TICKET, wanted - shares)
        while low < high:
            qty = (low + high + 1) // 2
            fill = executor.quote("preview", symbol, day, "open", "buy", qty, close, "preview")
            if -fill.cash_change <= power:
                low = qty
            else:
                high = qty - 1
        if not low:
            break
        fill = executor.quote("preview", symbol, day, "open", "buy", low, close, "preview")
        shares += low
        power += fill.cash_change
    return shares, power


def state_line(state):
    sma = f"{state.sma200:,.2f}" if state.sma200 is not None else "暫缺"
    return (f"{state.session}｜TAIEX {state.taiex:,.2f} / SMA200 {sma}｜"
            f"低於連續 {state.below}/5 日｜高於連續 {state.above}/3 日｜{state.regime}")


def render(executor, state, atr, account, cutoff, discount, minimum):
    day = state.session
    power = executor.settlement.buying_power
    print(f"V3.2 手動紙上預覽｜{executor.mode_name}｜訊號 {cutoff}")
    print(state_line(state))
    print(f"國泰折扣 {discount:.2f}｜每筆最低 NT$ {minimum}｜開盤代理滑價 25 bps")
    print(f"已扣待付款的交割可用現金 NT$ {power:,.2f}。次日股數按本日收盤估計。")
    print("操作    代號      現有     目標     差額    收盤價      停損參考")
    targets = sorted(executor.targets.items(), key=lambda item: (item[1].rank, item[0]))
    ordered = list(dict.fromkeys([s for s, _ in targets] + list(executor.positions)))
    slots = sum(s != CORE for s in executor.positions)
    for symbol in ordered:
        bar = executor.market.bars.get((day, symbol))
        position = executor.positions.get(symbol)
        current = position.remaining if position else 0
        target = executor.targets.get(symbol)
        if bar is None or not executor.market.is_tradable(day, symbol):
            print(f"CHECK   {symbol:7} {current:6}   停牌或缺價，人工確認")
            continue
        desired = 0 if position and position.pending else target.shares if target else current
        if desired > current:
            if current or symbol == CORE or slots < executor.stock_slots:
                shares, power = affordable(executor, day, symbol, bar.close, desired - current, power)
                desired = current + shares
                slots += current == 0 and symbol != CORE and shares > 0
            else:
                desired = current
        stop = None
        if symbol != CORE and desired and isfinite(atr.get(symbol, float("nan"))):
            peak = max(bar.close, executor.peaks.get(symbol, bar.close))
            stop = catastrophe_stop(peak, bar.close, dec(atr[symbol]))
        action = "BUY" if desired > current else "SELL" if desired < current else "HOLD"
        print(f"{action:6}  {symbol:7} {current:6}   {desired:6}  {desired-current:+6}  {bar.close:8}   {stop or '—'}")
    if not ordered:
        print("本日無持股或目標。")
    if account.get("assumed_empty"):
        print("本次以空帳戶及全數已交割本金估算。")
    print(f"預留買單後的交割可用現金 NT$ {power:,.2f}。待入帳的賣款依 T+2 才能使用。")
    print("每筆零股 1–999 股。智慧單若按盤中觸價，會與此策略的收盤確認不同。")


def read_result(meta, capital, requested):
    report = json.loads((ARTIFACTS / "v32_report.json").read_bytes())
    if report.get("status") != "evaluated_paper_only" or report.get("bundle_sha256") != meta["bundle_sha256"]:
        raise ValueError("尚未有同一資料包的正式 Dev 架構比較。")
    return requested or report["winners"][str(10_000 if capital <= 10_000 else 500_000)]


def restore_account(executor, day, account):
    prior = executor.market.calendar[executor.sessions[day] - 1]
    for symbol, value in account.get("holdings", {}).items():
        units, peak = value["shares"], dec(value["peak_close"])
        close = executor.marks.get(symbol)
        if (type(units) is not int or units <= 0 or symbol not in executor.market.symbols
                or close is None or not peak.is_finite() or peak <= ZERO):
            raise ValueError(f"持倉股數、成本尺度或峰值無效 {symbol}")
        fill = executor.quote(f"existing-{symbol}", symbol, day, "open", "buy", units, close, "local_holding")
        executor.settlement = Settlement(-fill.cash_change)
        executor.buy(fill, prior, ENSEMBLE)
        executor.peaks[symbol] = peak
    settled = dec(account["settled"])
    debit, credit = dec(account.get("pending_buy", 0)), dec(account.get("pending_sell", 0))
    if not all(x.is_finite() for x in (settled, debit, credit)) or not ZERO <= debit <= settled or credit < 0:
        raise ValueError("已交割現金或 T+2 待收／待付金額無效。")
    index = executor.sessions[day]
    executor.settlement = Settlement(settled, {index + 2: debit}, {index + 2: credit}, index)
    executor.result.equity.append(executor.equity(day))


def checklist(args, account):
    cfg, stocks = stock_input()
    day = args.as_of or stocks.calendar[-1]
    if day != stocks.calendar[-1]:
        raise ValueError(f"正式檢查表使用最新已驗證收盤 {stocks.calendar[-1]}。")
    data, folds, meta = load_bundle_v32(ARTIFACTS)
    try:
        require_universe(data, folds, meta)
    except UniverseGate:
        print(state_line(slow_bear({d: row[0] for d, row in stocks.index.items() if d <= day})[day]))
        raise
    mode = read_result(meta, args.capital, args.mode)
    oof, _ = authenticated_scores(ARTIFACTS, meta, "oof")
    production, meta_fit = authenticated_scores(ARTIFACTS, meta, "production_scores")
    if date.fromisoformat(meta_fit["production"]["as_of"]) != day or production.signal_date.max() != day:
        raise ValueError("最新生產分數或行情日期不一致。")
    states, atr, above = market_inputs(cfg, stocks)
    market = market_with_core(stocks)
    executor = V32Executor(cathay_config(cfg, day, args.capital, discount=args.discount, minimum=args.min_fee),
                           market, {}, mode=mode)
    dated_scores = daily_scores(oof, ENSEMBLE)
    dates = sorted(dated_scores)
    anchor = executor.sessions[dates[0]]
    session = executor.sessions[day]
    for prior in market.calendar[anchor:session]:
        if scheduled_rebalance(executor.sessions[prior], anchor):
            rank_day = dates[bisect_right(dates, prior) - 1]
            executor.smoothed = smooth_scores(dated_scores[rank_day], executor.smoothed, ALPHA)
    for prior in market.calendar[:session + 1]:
        for symbol in market.symbols:
            if bar := market.bars.get((prior, symbol)):
                executor.marks[symbol] = bar.close
            elif action := market.actions.get((prior, symbol)):
                executor.marks[symbol] = action.reference
    executor.previous = day
    restore_account(executor, day, account)
    if executor.positions:
        executor.prior_regime = states[market.calendar[session - 1]].regime
        if executor.always_on:
            executor.prior_regime = Regime.BULL
        executor.selected = tuple(s for s in executor.positions if s != CORE)
    latest = production.signal_date.max()
    executor.after_close(day, states[day], daily_scores(production, ENSEMBLE)[latest], atr[day],
                         rebalance=not executor.positions or scheduled_rebalance(session, anchor),
                         above_sma120=above.get(day, frozenset()))
    render(executor, states[day], atr[day], account, latest, args.discount, args.min_fee)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capital", type=int, default=10_000)
    parser.add_argument("--mode", choices=MODES, help="紙上預覽指定架構，預設採 Dev 勝出的架構")
    parser.add_argument("--discount", type=float, default=CATHAY_DISCOUNT)
    parser.add_argument("--min-fee", type=int, default=CATHAY_MINIMUM)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--account", type=Path, help="本機 JSON，含 settled、pending_buy、pending_sell 與 holdings")
    args = parser.parse_args()
    if args.capital <= 0 or not 0 < args.discount <= 1 or args.min_fee < 1:
        parser.error("capital 及 min-fee 必須為正數，discount 須介於 0 和 1 之間。")
    try:
        account = json.loads(args.account.read_text(encoding="utf-8-sig")) if args.account else {
            "settled": args.capital, "assumed_empty": True}
        checklist(args, account)
    except (FileNotFoundError, UniverseGate, ValueError, KeyError, ArithmeticError) as error:
        print(f"V3.2 檢查表未啟用。{error}。請參閱 artifacts/v32/v32_report.md。")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
