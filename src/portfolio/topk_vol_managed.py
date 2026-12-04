"""Close-scheduled Top-K allocation on the verified raw-price TWSE ledger."""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from math import isfinite

import numpy as np
from ml_dataset.ranking_dataset import percentile_rank

from twquant.engine import Executor, Fill, Signal, Trade
from twquant.market import ZERO, dec


@dataclass(frozen=True)
class Rules:
    k: int = 8
    exit_rank: int = 16
    rebalance_days: int = 20
    max_weight: float = 0.20
    trade_band: float = 0.03
    buy_attempts: int = 3  # Close+1, +2, +3; proceeds from +1 are usable at +3.
    trend_days: int = 100
    regime_days: int = 120
    score_alpha: float = 1.0
    stop_floor: float = 0.15
    stop_atr: float = 4.0
    crisis_vol: float | None = None
    bear_exposure: float = 0.30

    def __post_init__(self):
        if not (0 < self.k <= self.exit_rank and self.rebalance_days > 0 and self.buy_attempts > 0
                and 0 < self.max_weight <= 1 and 0 <= self.trade_band < 1
                and self.trend_days in (100, 120) and self.regime_days in (120, 200)
                and 0 < self.score_alpha <= 1 and 0 < self.stop_floor < 1 and self.stop_atr > 0
                and (self.crisis_vol is None or self.crisis_vol > 0) and 0 <= self.bear_exposure <= 0.95):
            raise ValueError("Invalid portfolio rules")


V25_RULES = Rules(exit_rank=18, rebalance_days=40, trade_band=0.05, trend_days=120, regime_days=200,
                  score_alpha=0.5, stop_floor=0.18, stop_atr=4.5, crisis_vol=0.28)


@dataclass
class TradePlan:
    symbol: str
    signal_date: date
    planned_execution_date: date | None
    model_score: float | None
    cross_sectional_rank: int | None
    target_weight: float
    catastrophe_trailing_stop: float | None
    exit_rule: str
    side: str
    estimated_cost: Decimal
    model_version: str
    target_notional: Decimal
    order_reason: str = ""
    attempts: int = 0
    execution_date: date | None = None
    last_execution_date: date | None = None
    executed_shares: int = 0
    actual_cost: Decimal = ZERO
    status: str = "queued"

    def __post_init__(self):
        if not self.order_reason:
            self.order_reason = self.exit_rule


@dataclass
class Position(Trade):
    additions: list[Fill] = field(default_factory=list)
    initial_stop_live: Decimal | None = None  # Compatible with the existing optional exit-policy hooks.

    @property
    def costs(self):
        return super().costs + sum((fill.cost for fill in self.additions), ZERO)

    @property
    def gross_pnl(self):
        gross = super().gross_pnl
        return None if gross is None else gross - sum((fill.gross for fill in self.additions), ZERO)


def volatility_target(panel):
    mask = np.array([2015 <= day.year <= 2018 for day in panel.calendar])
    values = panel.taiex_vol20[mask & np.isfinite(panel.taiex_vol20)]
    if not len(values):
        raise ValueError("TAIEX volatility calibration has no 2015–2018 observations")
    return float(np.percentile(values, 75))


def gross_exposure(target_vol, current_vol, close, sma, rules=Rules()):
    if not all(isfinite(x) for x in (current_vol, close, sma)):
        return None
    if rules.crisis_vol is not None:
        if close <= sma:
            return rules.bear_exposure
        scale = np.clip(rules.crisis_vol / current_vol, 0.55, 1.0) if current_vol > 0 else 1.0
        return float(0.95 * scale)
    scale = np.clip(target_vol / current_vol, 0.25, 1.0) if current_vol > 0 else 1.0
    return float(0.95 * scale * (1.0 if close > sma else 0.25))


def inverse_vol_weights(volumes, exposure, cap):
    """Redistribute capped weight among uncapped names; keep infeasible excess in cash."""
    weights = {}
    inverse = {s: 1 / max(vol, 1e-6) for s, vol in volumes.items() if isfinite(vol) and vol >= 0}
    remaining = min(exposure, cap * len(inverse))
    while inverse:
        total = sum(inverse.values())
        capped = [s for s, inv in inverse.items() if remaining * inv / total > cap]
        if not capped:
            weights.update({s: remaining * inv / total for s, inv in inverse.items()})
            break
        for symbol in capped:
            weights[symbol] = cap
            del inverse[symbol]
            remaining -= cap
    return weights


def catastrophe_stop(peak, price, atr20, rules=Rules()):
    return peak * (1 - max(rules.stop_floor, rules.stop_atr * atr20 / price))


def smooth_scores(current, previous, alpha):
    if alpha == 1:
        return current
    symbols = [s for s, value in current.items() if isfinite(value)]
    ranks = percentile_rank(np.array([current[s] for s in symbols]))
    return {s: alpha * rank + (1 - alpha) * previous.get(s, rank)
            for s, rank in zip(symbols, ranks, strict=True)}


class PortfolioExecutor(Executor):
    """Only the portfolio order policy differs from V1. Step, quotes and ledger are shared."""

    def __init__(self, cfg, market, rules=Rules()):
        super().__init__(cfg, market, "A")
        self.rules = rules
        self.orders: dict[str, TradePlan] = {}
        self.plans: list[TradePlan] = []
        self.lot_attempts = None

    def submit(self, plan):
        if old := self.orders.get(plan.symbol):
            old.status = "superseded"
        self.orders[plan.symbol] = plan
        self.plans.append(plan)

    def next_session(self, day):
        i = self.sessions[day] + 1
        return self.market.calendar[i] if i < len(self.market.calendar) else None

    def buy_quote(self, day, symbol, shares, reason):
        trade = self.positions.get(symbol)
        trade_id = trade.entry.trade_id if trade else f"{day}-{symbol}"
        bar = self.execution_bar(day, symbol)
        opening = bar.opening_time if bar and bar.opening_time else time(9)
        if not self.market.available(datetime.combine(day, opening), symbol):
            self.event(day, symbol, "ineligible", trade_id)
            return None
        if bar is None or not self.market.is_tradable(day, symbol) or bar.open >= bar.bounds(day)[1]:
            self.event(day, symbol, "open_limit_up" if bar and bar.open >= bar.bounds(day)[1]
                       else self.market.state(day, symbol), trade_id)
            return None
        return self.quote(trade_id, symbol, day, "open", "buy", shares, bar.open, reason)

    def buy(self, fill, signal_date, model="endpoint"):
        self.settlement.record(fill.cash_change)
        if trade := self.positions.get(fill.symbol):
            trade.remaining += fill.shares
            trade.allocation -= fill.cash_change
            trade.additions.append(fill)
        else:
            # These inherited fields are used only for corporate action/bookkeeping.
            signal = Signal(fill.symbol, datetime.combine(signal_date, self.cfg.signal.decision_time),
                            dec(1), dec(1), fill.reason, model=model)
            price = fill.price
            trade = Position(fill, signal, fill.shares, price, None, None, ZERO, price, None,
                             None, dec(1), price, None, 0, ZERO, len(self.sessions) + 1,
                             -fill.cash_change, price, initial_stop_live=price)
            self.positions[fill.symbol] = trade
            self.result.trades.append(trade)
        self.marks[fill.symbol] = fill.price
        self.result.fills.append(fill)

    def at_open(self, day, trade, bar):
        if trade.pending:
            self.stop_order(day, "open", trade, bar.open, bar.bounds(day)[0], trade.pending)

    def during_day(self, day, trade, bar):
        if trade.remaining:
            trade.sessions = max(1, trade.sessions)
            self.observe(trade, bar.low)
            self.observe(trade, bar.high)

    def _record_execution(self, plan, start):
        for fill in self.result.fills[start:]:
            plan.execution_date = plan.execution_date or fill.session
            plan.last_execution_date = fill.session
            plan.executed_shares += fill.shares
            plan.actual_cost += fill.cost

    def _sell_plan(self, day, plan, trade, bar):
        if plan.side == "exit":
            if not trade:
                return "position_closed"
            if trade.pending is None:
                trade.pending = plan.exit_rule
                if bar:
                    start = len(self.result.fills)
                    self.at_open(day, trade, bar)
                    self._record_execution(plan, start)
            return "filled" if not trade.remaining else "deferred"
        if not trade or trade.pending:
            return "position_unavailable"
        if bar is None or bar.open <= bar.bounds(day)[0]:
            self.event(day, plan.symbol, "sell_locked_at_limit" if bar else self.market.state(day, plan.symbol),
                       trade.entry.trade_id)
            return "deferred"
        lot = self.cfg.risk.lot_size
        delta = trade.remaining - int(plan.target_notional / bar.open)
        # Round the adjustment toward zero, and leave at least one lot on a resize.
        shares = min(delta, trade.remaining - lot) // lot * lot
        if shares < lot:
            return "below_round_lot"
        start = len(self.result.fills)
        executed = plan.executed_shares
        self.sell(day, "open", trade, bar.open, plan.order_reason, shares)
        self._record_execution(plan, start)
        return "filled" if plan.executed_shares - executed >= shares else "deferred"

    def _buy_plan(self, day, plan, trade, bar):
        if trade and trade.pending:
            return "position_unavailable"
        if not trade and len(self.positions) >= self.rules.k:
            self.event(day, plan.symbol, "portfolio_limit")
            return "deferred"
        lot = self.cfg.risk.lot_size
        quote = self.buy_quote(day, plan.symbol, lot, plan.order_reason)
        if quote is None:
            return "deferred"
        if self.lot_attempts is not None:
            self.lot_attempts.setdefault((plan.signal_date, plan.symbol),
                                         (day, float(-quote.cash_change), float(self.settlement.buying_power)))
        current = trade.remaining if trade else 0
        desired = int((plan.target_notional / bar.open - current) / lot)
        if self.cfg.execution.maximum_order_shares is not None:
            desired = min(desired, self.cfg.execution.maximum_order_shares // lot)
        if desired < 1:
            self.event(day, plan.symbol, "below_round_lot")
            return "below_round_lot"
        low, high = 0, desired
        power = self.settlement.buying_power
        while low < high:
            mid = (low + high + 1) // 2
            fill = self.quote(quote.trade_id, plan.symbol, day, "open", "buy", mid * lot, bar.open, plan.order_reason)
            if -fill.cash_change <= power:
                low = mid
            else:
                high = mid - 1
        if low < desired and (not low or plan.attempts < self.rules.buy_attempts):
            self.event(day, plan.symbol, "insufficient_settled_cash", quote.trade_id)
            return "deferred"
        start = len(self.result.fills)
        self.buy(self.quote(quote.trade_id, plan.symbol, day, "open", "buy", low * lot, bar.open,
                            plan.order_reason), plan.signal_date, plan.model_version)
        self._record_execution(plan, start)
        return "filled" if low == desired else "partial_cash_limit"

    def entries(self, day, signals, prior_marks):
        if signals:
            raise ValueError("Portfolio orders must be submitted as close plans")
        pending = sorted(self.orders.values(), key=lambda p: (p.side == "buy", p.cross_sectional_rank or 999, p.symbol))
        for plan in pending:
            if day <= plan.signal_date:
                continue
            trade = self.positions.get(plan.symbol)
            bar = self.execution_bar(day, plan.symbol)
            plan.attempts += 1
            if plan.side == "buy":
                status = self._buy_plan(day, plan, trade, bar)
            else:
                status = self._sell_plan(day, plan, trade, bar)
            if status == "deferred" and plan.side != "exit" and plan.attempts >= self.rules.buy_attempts:
                status = "expired"
            plan.status = status
            if status != "deferred":
                del self.orders[plan.symbol]

    def step(self, day, signals):
        start = len(self.result.fills)
        # Executor retries pending full exits before calling entries(). Capture those fills separately.
        exits = {s: order for s, order in self.orders.items() if order.side == "exit"}
        already_pending = {s for s in exits if s in self.positions and self.positions[s].pending}
        super().step(day, signals)
        for fill in self.result.fills[start:]:
            plan = exits.get(fill.symbol)
            if plan and (fill.side == "redeem" or (fill.side == "sell" and fill.symbol in already_pending)):
                plan.execution_date = plan.execution_date or day
                plan.last_execution_date = day
                plan.executed_shares += fill.shares
                plan.actual_cost += fill.cost
                if fill.symbol not in self.positions:
                    plan.status = "filled" if fill.side == "sell" else "corporate_redemption"


class EndpointExecutor(PortfolioExecutor):
    """Probe actual regular-lot entry/exit opens for a future target using the same step."""

    def __init__(self, cfg, market, signal_date, entry, exit_, symbols):
        super().__init__(cfg, market)
        self.signal_date, self.entry, self.exit_, self.symbols = signal_date, entry, exit_, symbols

    def entries(self, day, signals, prior_marks):
        if day == self.entry:
            for symbol in self.symbols:
                if fill := self.buy_quote(day, symbol, self.cfg.risk.lot_size, "label_open"):
                    self.buy(fill, self.signal_date)

    def at_open(self, day, trade, bar):
        if day == self.exit_:
            self.stop_order(day, "open", trade, bar.open, bar.bounds(day)[0], "label_end")

    def during_day(self, day, trade, bar):
        pass


def label_opens(cfg, market, panel, start, end, columns):
    from dataclasses import replace
    from types import SimpleNamespace

    days = panel.calendar
    columns = [j for j in columns if np.isfinite(panel.adjusted_open[end, j])]
    cfg = replace(cfg, risk=SimpleNamespace(**(vars(cfg.risk) | {"initial_cash": 1_000_000_000})),
                  cost=SimpleNamespace(**(vars(cfg.cost) | {"slippage_bps": 10})))
    symbols = {panel.symbols[j]: j for j in columns}
    executor = EndpointExecutor(cfg, market, days[start], days[start + 1], days[end], symbols)
    for day in days[start + 1:end + 1]:
        executor.step(day, [])
    return {symbols[f.symbol] for f in executor.result.fills if f.side == "sell" and f.session == days[end]}


def rebalance_indices(calendar, start, end, rules):
    first = next(i for i, day in enumerate(calendar) if day >= start)
    return tuple(i for i in range(first, len(calendar), rules.rebalance_days) if calendar[i] <= end)


def rebalance_targets(executor, panel, i, scores, exposure):
    ranked = sorted((s for s, score in scores.items() if isfinite(score)), key=lambda s: (-scores[s], s))
    ranks = {s: rank for rank, s in enumerate(ranked, 1)}
    columns = {s: j for j, s in enumerate(panel.symbols)}
    trend_days = executor.rules.trend_days
    trend = getattr(panel, f"sma{trend_days}")[i]
    retained, exits = [], {}
    for symbol, trade in executor.positions.items():
        j = columns[symbol]
        queued = executor.orders.get(symbol)
        if trade.pending or (queued and queued.side == "exit"):
            continue
        if not panel.tradable[i, j]:
            exits[symbol] = "untradable"
        elif ranks.get(symbol, 0) > executor.rules.exit_rank:
            exits[symbol] = "rank_buffer"
        elif panel.close[i, j] < trend[j]:
            exits[symbol] = f"below_sma{trend_days}"
        else:
            retained.append(symbol)
    candidates = (s for s in ranked if s not in executor.positions and panel.tradable[i, columns[s]]
                  and panel.close[i, columns[s]] > trend[columns[s]]
                  and isfinite(panel.vol20[i, columns[s]]))
    selected = retained + list(candidates)[:max(0, executor.rules.k - len(retained))]
    weights = inverse_vol_weights({s: panel.vol20[i, columns[s]] for s in selected}, exposure,
                                  executor.rules.max_weight)
    return ranks, exits, weights


class ClosePlanner:
    """The frozen close-phase rules, shared by portfolio replay and paper trading."""

    def __init__(self, executor, panel, model_version, end=None, *, peaks=None, scores=None):
        self.executor, self.panel, self.model_version, self.end = executor, panel, model_version, end
        self.target_vol = volatility_target(panel) if executor.rules.crisis_vol is None else None
        self.peaks = {} if peaks is None else peaks
        self.previous_scores = {} if scores is None else scores
        self.columns = {s: j for j, s in enumerate(panel.symbols)}

    def plan(self, i, symbol, side, target, reason, scores, ranks, stop):
        executor, rules = self.executor, self.executor.rules
        day = self.panel.calendar[i]
        trade = executor.positions.get(symbol)
        mark = executor.marks[symbol]
        equity = executor.result.equity[-1].equity
        notional = equity * dec(target)
        current = trade.remaining if trade else 0
        lots = int(abs(notional / mark - current)) // executor.cfg.risk.lot_size
        shares = lots * executor.cfg.risk.lot_size
        price_side = "buy" if side == "buy" else "sell"
        cost = (executor.quote("estimate", symbol, day, "close", price_side, shares, mark, reason).cost
                if shares else ZERO)
        scheduled = executor.next_session(day)
        exit_rule = reason if side == "exit" else (
            f"rank_above_{rules.exit_rank}_or_below_sma{rules.trend_days}_or_untradable;catastrophe_trailing")
        if scheduled is not None and self.end is not None and scheduled > self.end:
            scheduled = None
        executor.submit(TradePlan(symbol, day, scheduled,
                                  scores.get(symbol), ranks.get(symbol), target, stop, exit_rule, side,
                                  cost, self.model_version, notional, order_reason=reason))

    def after_close(self, i, scores, *, rebalance, lot_audit=None):
        executor, panel, rules = self.executor, self.panel, self.executor.rules
        day = panel.calendar[i]
        # A stock may be closed and reopened at the same open. Key peak history by trade ID.
        current_peaks = {}
        stops = {}
        if rebalance and not scores:
            raise ValueError(f"No cross-sectional predictions on scheduled close {day}")
        if rebalance:
            scores = smooth_scores(scores, self.previous_scores, rules.score_alpha)
            self.previous_scores = scores
        provisional_ranks = {s: rank for rank, s in enumerate(
            sorted((s for s in scores if isfinite(scores[s])), key=lambda s: (-scores[s], s)), 1)}
        for j, symbol in enumerate(panel.symbols):
            if not (trade := executor.positions.get(symbol)):
                continue
            trade_id = trade.entry.trade_id
            price = panel.close[i, j]
            peak = self.peaks.get(trade_id, price)
            current = float(np.fmax(peak, price))
            if isfinite(current):
                current_peaks[trade_id] = current
            if not (isfinite(price) and isfinite(panel.atr20[i, j])):
                continue
            stop = catastrophe_stop(current_peaks[trade_id], price, panel.atr20[i, j], rules)
            stops[symbol] = max(0.0, stop / panel.raw_scale[i, j])
            old = executor.orders.get(symbol)
            if not trade.pending and not (old and old.side == "exit") and price < stop:
                self.plan(i, symbol, "exit", 0, "catastrophe_trailing", scores, provisional_ranks, stops[symbol])
        self.peaks = current_peaks
        if not rebalance:
            return stops
        regime = getattr(panel, f"taiex_sma{rules.regime_days}")
        exposure = gross_exposure(self.target_vol, panel.taiex_vol20[i], panel.taiex[i], regime[i], rules)
        if exposure is None:
            executor.event(day, None, "index_history_unavailable")
            return stops
        ranks, exits, weights = rebalance_targets(executor, panel, i, scores, exposure)
        if lot_audit is not None:
            equity = float(executor.result.equity[-1].equity)
            trend = getattr(panel, f"sma{rules.trend_days}")[i]
            uncapped = inverse_vol_weights({s: panel.vol20[i, self.columns[s]] for s in weights}, exposure, 1.0)
            for symbol, rank in ranks.items():
                if rank > rules.k:
                    break
                j = self.columns[symbol]
                held = executor.positions.get(symbol)
                lot_audit.append(dict(signal_date=day, symbol=symbol, rank=rank, target_weight=weights.get(symbol),
                                      uncapped_weight=uncapped.get(symbol),
                                      target_gross=exposure, signal_equity=equity,
                                      held_shares=held.remaining if held else 0,
                                      trend_eligible=bool(panel.tradable[i, j] and panel.close[i, j] > trend[j]
                                                          and isfinite(panel.vol20[i, j])),
                                      planned_open=executor.next_session(day)))
        for symbol, reason in exits.items():
            self.plan(i, symbol, "exit", 0, reason, scores, ranks, stops.get(symbol))
        for symbol, weight in weights.items():
            trade = executor.positions.get(symbol)
            equity = executor.result.equity[-1].equity
            current = float(trade.remaining * executor.marks[symbol] / equity) if trade else 0.0
            if trade and abs(weight - current) < rules.trade_band:
                continue
            side = "buy" if weight > current else "trim"
            j = self.columns[symbol]
            stop = stops.get(symbol)
            if stop is None and isfinite(panel.atr20[i, j]):
                price = panel.close[i, j]
                stop = max(0.0, catastrophe_stop(price, price, panel.atr20[i, j], rules) / panel.raw_scale[i, j])
            self.plan(i, symbol, side, weight, "rebalance_resize" if trade else "new_position", scores, ranks, stop)
        return stops


def replay(cfg, market, panel, score, model_version, start, end, rules=Rules(), *, lot_audit=None,
           schedule=None):
    """score receives a close date and returns a symbol -> score mapping for that close."""
    cfg.check(start, end)
    if start < date(2019, 1, 1):
        raise ValueError("Portfolio replay must follow the completed 2015–2018 volatility calibration")
    executor = PortfolioExecutor(cfg, market, rules)
    if lot_audit is not None:
        executor.lot_attempts = {}
    schedule = set(rebalance_indices(panel.calendar, start, end, rules) if schedule is None else schedule)
    planner = ClosePlanner(executor, panel, model_version, end)
    for i, day in enumerate(panel.calendar):
        if start <= day <= end:
            executor.step(day, [])
            planner.after_close(i, score(day) if i in schedule else {}, rebalance=i in schedule, lot_audit=lot_audit)
    for plan in executor.orders.values():
        plan.status = "open_at_end"
    if lot_audit is not None:
        for row in lot_audit:
            attempt = executor.lot_attempts.get((row["signal_date"], row["symbol"]))
            row.update(executable_buy_day=attempt[0] if attempt else None,
                       one_lot_payable=attempt[1] if attempt else None,
                       buying_power_at_attempt=attempt[2] if attempt else None)
    return executor.result, executor.plans
