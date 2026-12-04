"""Render a manual V3 paper checklist from local, dated data and account inputs."""

import argparse
from datetime import date
import json
from math import isfinite
from pathlib import Path

import pandas as pd

from data_collector.v3_macro_etf import CACHE, ETF
from portfolio.v3_data import etf_market, read_scores, rotation_atr, verified_market
from portfolio.v3_odd_lot_engine import (
    ALPHA, CADENCE, CORE, ENSEMBLE, INVERSE, MAX_TICKET, MODES, OddLotExecutor,
    close_stop, odd_config,
)
from portfolio.topk_vol_managed import smooth_scores
from portfolio.v3_regime import market_states
from twquant.market import ZERO, dec
from twquant.settlement import Settlement


def render(executor, state, atr, account, cutoff):
    day = state.session
    power = executor.settlement.buying_power
    print(f"V3 紙上檢查表｜{executor.mode_name}｜收盤 {day}｜{state.regime}｜{state.source}")
    print(f"TAIEX {state.taiex:,.2f} / SMA200 {state.sma200:,.2f} / SMA20 {state.sma20:,.2f}")
    vix = f"{state.vix:.2f}（{state.vix_pct:.2%}）" if isfinite(state.vix_pct) else "未達可用條件"
    pc = f"{state.pc_oi_ratio:.2f}%" if isfinite(state.pc_oi_ratio) else "缺值"
    print(f"VIXTWN {vix}｜TXO P/C OI {pc}｜分數日期 {cutoff or '缺值'}")
    print(f"結算本金可用 NT$ {power:,.2f}。次一交易日參考股數按本日收盤估計。")
    print("操作    代號      現有     目標     差額    收盤價      停損參考")
    targets = sorted(executor.targets.items(), key=lambda item: (item[1].rank, item[0]))
    ordered = list(dict.fromkeys([s for s, _ in targets] + list(executor.positions)))
    inverse_target = INVERSE in executor.targets
    for symbol in ordered:
        bar = executor.market.bars.get((day, symbol))
        position = executor.positions.get(symbol)
        current = 0 if position is None else position.remaining
        target = executor.targets.get(symbol)
        if bar is None:
            print(f"CHECK   {symbol:7} {current:6}   停牌或缺價，人工確認")
            continue
        desired = current
        if position and position.pending:
            desired = 0
        elif target:
            desired = int(target.notional / bar.close)
            incompatible = any((s != INVERSE if inverse_target else s == INVERSE) for s in executor.positions)
            if incompatible:
                desired = min(desired, current)
            left = max(0, desired - current)
            purchased = 0
            while left > 0:
                lo, hi = 0, min(MAX_TICKET, left)
                while lo < hi:
                    candidate = (lo + hi + 1) // 2
                    cost = -executor.quote("preview", symbol, day, "open", "buy", candidate,
                                           bar.close, "preview").cash_change
                    if cost <= power:
                        lo = candidate
                    else:
                        hi = candidate - 1
                if lo == 0:
                    break
                power += executor.quote("preview", symbol, day, "open", "buy", lo, bar.close, "preview").cash_change
                purchased += lo
                left -= lo
            if desired > current:
                desired = current + purchased
        stop = "—"
        if symbol not in ETF and (desired or current) and isfinite(atr.get(symbol, float("nan"))):
            peak = max(bar.close, executor.peaks.get(symbol, bar.close))
            stop = str(close_stop(peak, bar.close, dec(atr[symbol])))
        elif symbol == INVERSE and (desired or current):
            peak = max(bar.close, executor.peaks.get(symbol, bar.close))
            stop = f"{peak * dec('.92'):.4f}（收盤峰值門檻）"
        action = "BUY" if desired > current else "SELL" if desired < current else "HOLD"
        print(f"{action:6}  {symbol:7} {current:6}   {desired:6}  {desired-current:+6}  {bar.close:8}   {stop}")
    if not ordered:
        print("本日無持股或目標。")
    if account.get("assumed_empty"):
        print("本次以空帳戶及全數已交割本金估算。")
    print("T+2 未交割賣款不列入可用現金，每筆零股 1–999 股。")
    print("觸發價按收盤規則計算。若券商智慧單用盤中觸價，執行結果會與本策略不同。")


def make_checklist(capital, mode, day, account):
    cfg, stocks = verified_market()
    market, _, blockers = etf_market(stocks, pd.read_parquet(CACHE / "etf.parquet"))
    if blockers or day not in market.calendar:
        raise ValueError("V3 inputs missing or as-of is not a verified exchange session")
    macro = pd.read_parquet(CACHE / "macro.parquet").set_index("session").to_dict(orient="index")
    states = market_states({d: float(stocks.index[d][0]) for d in stocks.calendar if d <= day}, macro)
    state = states[day]
    scores = read_scores()[0][ENSEMBLE]
    offset = market.calendar.index(min(scores))
    cadence = {key: scores[key] for i, key in enumerate(market.calendar)
               if key <= day and key in scores and (i - offset) % CADENCE == 0}
    cutoff = max(cadence, default=None)
    atr = rotation_atr(cfg, stocks)[day]
    executor = OddLotExecutor(odd_config(cfg, day, capital), market, {}, mode=mode)
    for symbol in market.symbols:
        mark = next((market.bars[d, symbol].close for d in reversed(market.calendar)
                     if d <= day and (d, symbol) in market.bars), None)
        if mark is not None:
            executor.marks[symbol] = mark
    for rebalance_day in sorted(cadence):
        if rebalance_day != cutoff:
            executor.smoothed = smooth_scores(cadence[rebalance_day], executor.smoothed, ALPHA)
    executor.previous = day
    executor.short_high_vix = float(account.get("inverse_peak_vix", 0))
    executor.short_blocked = bool(account.get("same_red_squeeze_exit", False))
    prior = market.calendar[executor.sessions[day] - 1]
    holdings = account.get("holdings", {})
    for symbol, position in holdings.items():
        units = position["shares"]
        if type(units) is not int or units <= 0 or symbol not in market.symbols:
            raise ValueError(f"Invalid holding {symbol}")
        close = executor.marks.get(symbol)
        if close is None or dec(position["peak_close"]) <= 0:
            raise ValueError(f"Missing price or peak for {symbol}")
        fill = executor.quote(f"existing-{symbol}", symbol, day, "open", "buy", units, close, "local_holding")
        executor.settlement = Settlement(-fill.cash_change)
        executor.buy(fill, prior, ENSEMBLE)
        executor.peaks[symbol] = dec(position["peak_close"])
    settled = dec(account["settled"])
    debit = dec(account.get("pending_buy", 0))
    credit = dec(account.get("pending_sell", 0))
    if not ZERO <= debit <= settled or credit < 0:
        raise ValueError("Invalid settled cash or pending T+2 amounts")
    index = executor.sessions[day]
    executor.settlement = Settlement(settled, {index + 2: debit}, {index + 2: credit}, index)
    executor.result.equity.append(executor.equity(day))
    should_rebalance = bool(cutoff) and (not holdings or cutoff == day or account.get("rebalance_today", False))
    if holdings and not should_rebalance:
        executor.prior_regime = states[prior].regime
        if cutoff and cutoff < day:
            executor.smoothed = smooth_scores(cadence[cutoff], executor.smoothed, ALPHA)
            executor.selected = tuple(sorted(executor.smoothed, key=lambda s: (-executor.smoothed[s], s))[:4])
    # Use the previously ranked basket for a same-session initialization or a regime transition.
    rank_score = cadence.get(cutoff) if should_rebalance else None
    executor.after_close(day, state, rank_score, atr, rebalance=should_rebalance)
    render(executor, state, atr, account, cutoff)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capital", type=int, default=10_000)
    parser.add_argument("--mode", choices=MODES, default="V3-B")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Completed session to review")
    parser.add_argument("--account", type=Path, help="Local JSON containing settled cash, pending cash and holdings")
    args = parser.parse_args()
    if args.capital <= 0:
        parser.error("--capital must be positive")
    account = json.loads(args.account.read_text(encoding="utf-8-sig")) if args.account else {
        "settled": args.capital, "assumed_empty": True}
    day = args.as_of or max(pd.read_parquet(CACHE / "etf.parquet", columns=["session"]).session)
    make_checklist(args.capital, args.mode, day, account)


if __name__ == "__main__":
    main()
