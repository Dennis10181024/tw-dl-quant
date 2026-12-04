"""A daily event executor with separate open, intraday and close phases."""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, ROUND_FLOOR
from typing import TYPE_CHECKING

from .config import Config
from .market import ZERO, Action, Bar, Market, dec, money, price_on_tick
from .settlement import Settlement

if TYPE_CHECKING:
    from strategies.momentum_vcp import MomentumPosition


@dataclass(frozen=True)
class Signal:
    symbol: str
    timestamp: datetime
    atr: Decimal
    turnover: Decimal
    reason: str
    probability: float | None = None
    model: str = "rules-v1"
    setup_low: Decimal | None = None

    def __post_init__(self):
        if (not time(13, 30) <= self.timestamp.time() <= time(21, 30)
                or not all(value.is_finite() and value > 0 for value in (self.atr, self.turnover))
                or (self.setup_low is not None and
                    (not self.setup_low.is_finite() or self.setup_low <= 0))
                or (self.probability is not None and not 0 <= self.probability <= 1)):
            raise ValueError("Invalid signal")


@dataclass(frozen=True)
class Fill:
    trade_id: str
    symbol: str
    session: date
    phase: str
    side: str
    shares: int
    price: Decimal
    fee: Decimal
    tax: Decimal
    impact: Decimal
    reason: str
    executed_at: datetime | None = None

    @property
    def gross(self):
        return money(self.price * self.shares)

    @property
    def cost(self):
        return self.fee + self.tax + self.impact

    @property
    def cash_change(self):
        return (self.gross if self.side in {"sell", "redeem"} else -self.gross) - self.cost


@dataclass(frozen=True)
class EntryLevels:
    stop: Decimal
    risk_unit: Decimal
    first_target: Decimal | None
    second_target: Decimal | None


@dataclass
class Trade:
    entry: Fill
    signal: Signal
    remaining: int
    initial_stop: Decimal
    first_target: Decimal | None
    final_target: Decimal | None
    planned_risk: Decimal
    stop: Decimal
    target1: Decimal | None
    target2: Decimal | None
    atr: Decimal
    next_stop: Decimal
    trailing_distance: Decimal | None
    tp1_shares: int
    tp1_fraction: Decimal
    max_sessions: int
    allocation: Decimal
    anchor: Decimal
    dividends: Decimal = ZERO
    exits: list[Fill] = field(default_factory=list)
    sessions: int = 0
    pending: str | None = None
    locked_shares: int = 0
    delivery: date | None = None
    mae: Decimal = ZERO
    mfe: Decimal = ZERO
    risk_unit: Decimal | None = None
    initial_stop_live: Decimal | None = None
    stop_trigger: str | None = None
    exit_state: "MomentumPosition | None" = None

    @property
    def costs(self):
        return self.entry.cost + sum((fill.cost for fill in self.exits), ZERO)

    @property
    def gross_pnl(self):
        if self.remaining:
            return None
        return sum((fill.gross for fill in self.exits), ZERO) + self.dividends - self.entry.gross

    @property
    def net_pnl(self):
        gross = self.gross_pnl
        return None if gross is None else gross - self.costs


@dataclass(frozen=True)
class AccountDay:
    session: date
    cash: Decimal
    market_value: Decimal
    receivables: Decimal
    equity: Decimal
    stale_positions: int
    settled_cash: Decimal = ZERO
    pending_debit_t1: Decimal = ZERO
    pending_debit_t2: Decimal = ZERO
    pending_credit_t1: Decimal = ZERO
    pending_credit_t2: Decimal = ZERO
    buying_power: Decimal = ZERO
    undated_receivables: Decimal = ZERO


@dataclass
class Result:
    trades: list[Trade] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    equity: list[AccountDay] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)


class Executor:
    def __init__(self, cfg: Config, market: Market, mode: str, *, isolated: bool = False,
                 reference_lots: int | None = None, policy=None):
        if (policy is None and mode not in {"A", "B", "C"}) or (policy and policy.mode != mode):
            raise ValueError("Unknown exit policy")
        self.cfg, self.market, self.mode = cfg, market, mode
        self.policy = policy
        self.isolated = isolated
        self.reference_lots = reference_lots or (2 if mode == "B" else 1)
        self.sessions = {day: index for index, day in enumerate(market.calendar)}
        self.settlement = Settlement(money(dec(cfg.risk.initial_cash)))
        self.positions: dict[str, Trade] = {}
        self.marks: dict[str, Decimal] = {}
        self.receivables: list[tuple[date, Decimal]] = []
        self.undated_receivables = ZERO
        self.result = Result()
        self.previous: date | None = None

    @property
    def cash(self):
        return self.settlement.cash

    def execution_bar(self, day, symbol):
        if self.cfg.execution.lot_mode == "whole_lot":
            return self.market.bars.get((day, symbol))
        if day >= self.cfg.execution.first_session:
            return self.market.odd_bars.get((day, symbol))
        return None

    def event(self, session, symbol, reason, trade_id=None):
        self.result.events.append(dict(session=session, symbol=symbol, reason=reason, trade_id=trade_id))

    def quote(self, trade_id, symbol, day, phase, side, shares, price, reason) -> Fill:
        gross = price * shares
        cost = self.cfg.cost
        fee = max(dec(cost.minimum_fee), (gross * dec(cost.commission_rate)).to_integral_value(ROUND_FLOOR))
        tax = (gross * dec(cost.sell_tax_rate)).to_integral_value(ROUND_FLOOR) if side == "sell" else ZERO
        impact = money(gross * dec(cost.slippage_bps) / 10_000)
        bar = self.execution_bar(day, symbol)
        clock = (bar.opening_time or time(9)) if phase == "open" and bar else time(13, 30)
        return Fill(trade_id, symbol, day, phase, side, shares, price, fee, tax, impact, reason,
                    datetime.combine(day, clock))

    def equity(self, day: date, open_marks: bool = False) -> AccountDay:
        value = ZERO
        stale = 0
        for symbol, trade in self.positions.items():
            bar = self.market.bars.get((day, symbol))
            if bar is None:
                stale += 1
            value += trade.remaining * (bar.open if open_marks and bar else self.marks[symbol])
        receivables = sum((amount for _, amount in self.receivables), self.undated_receivables)
        return AccountDay(day, self.cash, value, receivables, self.cash + value + receivables, stale,
                          *self.settlement.balances(), self.undated_receivables)

    def entries(self, day: date, signals: list[Signal], prior_marks: dict[str, Decimal]):
        r, e = self.cfg.risk, self.cfg.exit
        opening_equity = self.equity(day, open_marks=True).equity
        for signal in sorted(signals, key=lambda item: item.symbol):
            symbol = signal.symbol
            key = day, symbol
            bar = self.execution_bar(day, symbol)
            if symbol in self.positions or len(self.positions) >= r.max_positions:
                self.event(day, symbol, "portfolio_limit")
                continue
            opening = bar.opening_time if bar and bar.opening_time is not None else time(9)
            if not self.market.available(datetime.combine(day, opening), symbol):
                self.event(day, symbol, "ineligible")
                continue
            if bar is None or bar.open >= bar.bounds(day)[1]:
                reason = self.market.state(day, symbol)
                self.event(day, symbol, "open_limit_up" if bar else
                           "odd_lot_bar_unavailable" if reason == "tradable" else reason)
                continue
            action = self.market.actions.get(key)
            if action is not None and symbol not in prior_marks:
                self.event(day, symbol, "missing_action_reference")
                continue
            scale = action.reference / prior_marks[symbol] if action else dec(1)
            atr = signal.atr * scale
            entry = bar.open
            if self.policy:
                levels = self.policy.entry_levels(signal, entry, scale)
                if levels is None:
                    self.event(day, symbol, "risk_below_minimum")
                    continue
                stop, risk = levels.stop, levels.risk_unit
                target1, target2 = levels.first_target, levels.second_target
            else:
                stop = price_on_tick(entry - dec(e.stop_atr) * atr, up=True)
                risk = entry - stop
                target1 = price_on_tick(entry + dec(e.tp1_r) * risk, up=True) if self.mode == "B" else None
                target2 = price_on_tick(entry + dec(
                    e.tp2_r if self.mode == "B" else e.single_target_r
                ) * risk, up=True)
            if stop >= entry:
                self.event(day, symbol, "no_valid_stop")
                continue
            budget = min(opening_equity * dec(r.max_weight), signal.turnover * dec(r.max_turnover_fraction))
            risk_budget = opening_equity * dec(r.risk_fraction)
            lot = r.lot_size
            available = self.settlement.buying_power
            max_lots = int(min(budget / entry, available / entry, risk_budget / risk) / lot)
            if self.isolated:
                # Potential outcome at a fixed fill size independent of other signals.
                max_lots = self.reference_lots if lot != 1 else self.reference_lots * 100
            maximum = self.cfg.execution.maximum_order_shares
            if maximum is not None:
                max_lots = min(max_lots, maximum // lot)
            trade_id = f"{signal.timestamp.date()}-{symbol}"

            def quotes(lots: int):
                shares = lots * lot
                buy = self.quote(trade_id, symbol, day, "open", "buy", shares, entry, signal.reason)
                sell = self.quote(trade_id, symbol, day, "intraday", "sell", shares, stop, "initial_stop")
                planned = -buy.cash_change - sell.cash_change
                if self.policy:
                    planned = max(planned, self.policy.risk_with_cost_buffer(entry, risk) * shares)
                return buy, planned

            def affordable(lots: int) -> bool:
                buy, planned = quotes(lots)
                if self.isolated:
                    return -buy.cash_change <= available
                return planned <= risk_budget and -buy.cash_change <= min(available, budget)

            low, high = 0, max_lots
            while low < high:
                middle = (low + high + 1) // 2
                if affordable(middle):
                    low = middle
                else:
                    high = middle - 1
            if low == 0:
                self.event(day, symbol, "size_or_cash_limit")
                continue
            if self.isolated and low != max_lots:
                self.event(day, symbol, "reference_size_or_cash_limit")
                continue
            fill, planned = quotes(low)
            count1 = max(1, int(low * dec(e.tp1_fraction))) * lot if self.mode == "B" and low >= 2 else 0
            if not count1 and self.policy is None:
                target1 = None
            trailing = dec(e.trailing_atr) * atr if self.mode == "C" else None
            trade = Trade(fill, signal, fill.shares, stop, target1, target2, planned, stop,
                          target1, target2, atr, stop, trailing, count1,
                          dec(count1) / fill.shares, e.max_sessions, -fill.cash_change, entry,
                          risk_unit=risk, initial_stop_live=stop)
            if self.policy:
                self.policy.on_entry(self, trade)
            self.positions[symbol] = trade
            self.marks[symbol] = entry
            self.settlement.record(fill.cash_change)
            self.result.trades.append(trade)
            self.result.fills.append(fill)

    def apply_action(self, action: Action, trade: Trade):
        day, symbol = action.session, action.symbol
        if action.kind == "cash_merger":
            gross = trade.remaining * action.cash_per_old
            tax = (gross * action.merger_tax_rate).to_integral_value(ROUND_FLOOR)
            fill = Fill(trade.entry.trade_id, symbol, day, "corporate", "redeem", trade.remaining,
                        action.cash_per_old, ZERO, tax, ZERO, "cash_merger",
                        datetime.combine(day, time(13, 30)))
            if action.pay_date:
                self.receivables.append((action.pay_date, fill.cash_change))
            else:
                self.undated_receivables += fill.cash_change
            trade.exits.append(fill)
            self.result.fills.append(fill)
            trade.remaining = 0
            del self.positions[symbol]
            self.event(day, symbol, "cash_merger_receivable", fill.trade_id)
            return
        credit = money(trade.remaining * action.cash_per_old)
        if credit:
            trade.dividends += credit
            self.receivables.append((action.pay_date, credit))
            self.event(day, symbol, "cash_dividend_entitlement", trade.entry.trade_id)
        if action.shares_per_old != 1:
            new_count = trade.remaining * action.shares_per_old
            fractional = new_count - int(new_count)
            if fractional:
                gross = fractional * action.fractional_price
                extra = gross.to_integral_value(ROUND_FLOOR) if action.fractional_round_down else money(gross)
                trade.dividends += extra
                if action.fractional_pay_date is not None:
                    self.receivables.append((action.fractional_pay_date, extra))
                else:
                    self.undated_receivables += extra
                self.event(day, symbol, "fractional_cash_entitlement" if action.fractional_pay_date
                           else "fractional_cash_payment_undated", trade.entry.trade_id)
            trade.locked_shares = max(0, int(new_count) - trade.remaining)
            trade.remaining = int(new_count)
            if action.delivery_date > day and (action.shares_per_old < 1 or action.replace_all_shares):
                trade.locked_shares = trade.remaining
            trade.delivery = action.delivery_date
            trade.tp1_shares = int(trade.tp1_shares * action.shares_per_old)
            self.event(day, symbol, "share_change", trade.entry.trade_id)
        scale = action.reference / self.marks[symbol]
        trade.stop = price_on_tick(trade.stop * scale, up=True)
        trade.next_stop = price_on_tick(trade.next_stop * scale, up=True)
        trade.initial_stop_live = price_on_tick(trade.initial_stop_live * scale, up=True)
        if trade.target2 is not None:
            trade.target2 = price_on_tick(trade.target2 * scale, up=True)
        if trade.target1 is not None:
            trade.target1 = price_on_tick(trade.target1 * scale, up=True)
        trade.anchor *= scale
        trade.atr *= scale
        if trade.trailing_distance is not None:
            trade.trailing_distance *= scale
        if self.policy:
            self.policy.on_action(trade, scale, action.shares_per_old)

    def sell(self, day, phase, trade: Trade, price, reason, requested=None) -> bool:
        symbol = trade.entry.symbol
        lot = self.cfg.risk.lot_size
        available = trade.remaining - trade.locked_shares
        shares = min(available, available if requested is None else requested) // lot * lot
        if self.cfg.execution.maximum_order_shares is not None:
            shares = min(shares, self.cfg.execution.maximum_order_shares)
        if shares:
            fill = self.quote(trade.entry.trade_id, symbol, day, phase, "sell", shares, price, reason)
            trade.exits.append(fill)
            self.result.fills.append(fill)
            trade.remaining -= shares
            self.settlement.record(fill.cash_change)
        if not trade.remaining:
            del self.positions[symbol]
        elif requested is None:
            trade.pending = reason
            self.event(day, symbol, "undelivered_or_odd_lot_residual", trade.entry.trade_id)
        return shares > 0

    def observe(self, trade: Trade, price: Decimal):
        change = price / trade.anchor - 1
        trade.mae = min(trade.mae, change)
        trade.mfe = max(trade.mfe, change)

    def stop_order(self, day, phase, trade, price, lower, reason):
        if reason in {"stop", "stop_gap"} and trade.stop_trigger is None:
            trade.stop_trigger = ("trailing" if self.mode == "C" and trade.stop > trade.initial_stop_live
                                  else "initial_or_protective")
        if price <= lower:
            trade.pending = reason
            self.event(day, trade.entry.symbol, "sell_locked_at_limit", trade.entry.trade_id)
            return
        self.sell(day, phase, trade, price, reason)

    def targets(self, day, phase, trade, price):
        if trade.target1 is not None and price >= trade.target1:
            target = price if phase == "open" else trade.target1
            if self.sell(day, phase, trade, target, "tp1", trade.tp1_shares):
                trade.target1 = None
                risk = dec(self.cfg.exit.stop_atr) * trade.atr
                adjusted = trade.anchor + dec(self.cfg.exit.post_tp1_stop_r) * risk
                trade.next_stop = max(trade.next_stop, price_on_tick(adjusted, up=True))
        if trade.remaining and price >= trade.target2:
            target = price if phase == "open" else trade.target2
            self.observe(trade, target)
            self.sell(day, phase, trade, target, "target")

    def at_open(self, day, trade: Trade, bar: Bar):
        lower, _ = bar.bounds(day)
        trade.stop = trade.next_stop
        self.observe(trade, bar.open)
        if trade.pending or bar.open <= trade.stop:
            reason = self.policy.stop_reason(trade, gap=True) if self.policy else "stop_gap"
            self.stop_order(day, "open", trade, bar.open, lower, trade.pending or reason)
        elif self.policy:
            self.policy.on_targets(self, day, "open", trade, bar)
        else:
            self.targets(day, "open", trade, bar.open)

    def during_day(self, day, trade: Trade, bar: Bar):
        lower, _ = bar.bounds(day)
        if not trade.pending and bar.low <= trade.stop:
            self.observe(trade, trade.stop)
            reason = self.policy.stop_reason(trade) if self.policy else "stop"
            self.stop_order(day, "intraday", trade, trade.stop, lower, reason)
        if not trade.pending and trade.remaining:
            self.observe(trade, bar.low)
            if self.policy:
                self.policy.on_targets(self, day, "intraday", trade, bar)
            else:
                self.targets(day, "intraday", trade, bar.high)
        if trade.remaining:
            self.observe(trade, bar.low)
            self.observe(trade, bar.high)
            if trade.sessions >= trade.max_sessions and trade.pending is None:
                self.stop_order(day, "close", trade, bar.close, lower, "timeout")
            if self.policy and trade.remaining and trade.pending is None:
                self.policy.on_close(trade, day, bar)
            elif trade.trailing_distance is not None:
                proposed = price_on_tick(bar.high - trade.trailing_distance, up=True)
                trade.next_stop = max(trade.next_stop, proposed)

    def validate_share_change(self, day, symbol, trade, action):
        if trade.locked_shares and trade.delivery > day:
            raise ValueError(f"{day} {symbol}: overlapping share delivery requires reconciliation")
        new_count = trade.remaining * action.shares_per_old
        if new_count != int(new_count) and action.fractional_price is None:
            raise ValueError(f"{day} {symbol}: fractional shares require cash-in-lieu reconciliation")
        if int(new_count) == 0:
            raise ValueError(f"{day} {symbol}: complete conversion to fractional cash requires reconciliation")

    def step(self, day: date, signals: list[Signal]):
        """Consume one session. Signals belong to the immediately preceding session."""
        if not self.cfg.admits_session(day) or day not in self.sessions:
            raise ValueError("Session outside the executable development calendar")
        index = self.sessions[day]
        if self.previous is not None:
            if index != self.sessions[self.previous] + 1:
                raise ValueError("Executor sessions must be consecutive")
        prior = self.market.calendar[index - 1] if index else None
        if any(s.timestamp.date() != prior or s.symbol not in self.market.symbols for s in signals):
            raise ValueError("Signals must come from the preceding exchange session")
        if len({signal.symbol for signal in signals}) != len(signals):
            raise ValueError("Duplicate entry signal")
        for symbol, trade in self.positions.items():
            action = self.market.actions.get((day, symbol))
            if action and action.shares_per_old != 1:
                self.validate_share_change(day, symbol, trade, action)
        self.settlement.advance(index)
        prior_marks = self.marks.copy()
        if prior is not None:
            for signal in signals:
                previous_bar = self.market.bars.get((prior, signal.symbol))
                if previous_bar:
                    prior_marks[signal.symbol] = previous_bar.close
        for symbol, trade in list(self.positions.items()):
            trade.sessions += 1
            if trade.delivery and day >= trade.delivery:
                trade.locked_shares, trade.delivery = 0, None
            action = self.market.actions.get((day, symbol))
            if action:
                self.apply_action(action, trade)
                self.marks[symbol] = action.reference
        for pay_date, amount in self.receivables:
            if pay_date <= day:
                self.settlement.settled += amount
        self.receivables = [(pay_date, amount) for pay_date, amount in self.receivables if pay_date > day]
        for symbol, trade in list(self.positions.items()):
            bar = self.execution_bar(day, symbol)
            if bar:
                self.at_open(day, trade, bar)
            else:
                state = self.market.state(day, symbol)
                self.event(day, symbol, "odd_lot_bar_unavailable" if state == "tradable" else state,
                           trade.entry.trade_id)
                if trade.sessions >= trade.max_sessions:
                    trade.pending = trade.pending or "timeout"
        self.entries(day, signals, prior_marks)
        for symbol, trade in list(self.positions.items()):
            bar = self.execution_bar(day, symbol)
            if bar:
                if trade.sessions == 0:
                    trade.sessions = 1
                self.during_day(day, trade, bar)
        self.marks.update({symbol: self.market.bars[day, symbol].close
                           for symbol in self.market.symbols if (day, symbol) in self.market.bars})
        self.result.equity.append(self.equity(day))
        self.previous = day



def run(cfg: Config, market: Market, signals: dict[date, list[Signal]], mode: str,
        *, start: date | None = None, end: date | None = None, isolated: bool = False,
        policy=None) -> Result:
    start, end = start or market.calendar[0], end or market.calendar[-1]
    cfg.check(start, end)
    executor = Executor(cfg, market, mode, isolated=isolated, policy=policy)
    previous = None
    for day in market.calendar:
        if start <= day <= end:
            executor.step(day, signals.get(previous, []))
        if day > end:
            break
        if day < start:
            executor.marks.update({symbol: market.bars[day, symbol].close
                                   for symbol in market.symbols if (day, symbol) in market.bars})
        previous = day
    return executor.result
