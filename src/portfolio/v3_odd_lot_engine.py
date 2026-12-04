"""V3 close decisions and next-session odd-lot replay on the shared T+2 executor."""

from dataclasses import dataclass, replace
from datetime import datetime, time
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from math import isfinite
from types import SimpleNamespace

from data_collector.v3_macro_etf import ETF
from oos.window import evaluation_config
from portfolio.topk_vol_managed import PortfolioExecutor, smooth_scores
from portfolio.v3_regime import Regime
from twquant.config import Execution
from twquant.engine import Fill
from twquant.market import ZERO, dec, money, price_on_tick


CORE, INVERSE = ETF
MODELS = ("ML1_v25", "DL1_v25", "DL2_v25")
ENSEMBLE = "ENS3_v3"
MODES = ("V3-A", "V3-B", "V3-C")
K, K_EXIT, CADENCE, ALPHA = 4, 10, 40, .5
STOCK_CAP, GREEN, YELLOW, HEDGE = map(dec, (".35", ".95", ".50", ".60"))
MAX_TICKET = 999


def scores_by_date(frame):
    if frame.duplicated(["signal_date", "symbol"]).any():
        raise ValueError("Duplicated OOF symbol/date")
    values = frame.dropna(subset=list(MODELS)).copy()
    values = values[values[list(MODELS)].apply(lambda col: col.map(isfinite)).all(axis=1)]
    values[ENSEMBLE] = values.groupby("signal_date")[list(MODELS)].rank(pct=True).mean(axis=1)
    return {name: {day: dict(zip(group.symbol, group[name], strict=True))
                   for day, group in values.groupby("signal_date")}
            for name in (*MODELS, ENSEMBLE)}


def close_stop(high, close, atr):
    return price_on_tick(high * (1 - max(dec(".18"), dec("4.5") * atr / close)))


def squeeze_signal(state, high_vix, close, peak):
    if peak and close < peak * dec(".92"):
        return "inverse_peak_stop"
    if high_vix and isfinite(state.vix) and state.taiex > state.sma20 and state.vix < .8 * high_vix:
        return "inverse_vix_reversal"
    return None


def odd_config(cfg, end, capital, slippage=25, minimum=1, discount=.6):
    if capital <= 0 or not 0 < discount <= 1 or not 0 <= slippage <= 100 or minimum < 1:
        raise ValueError("Invalid V3 commission, capital or slippage")
    risk = SimpleNamespace(**(vars(cfg.risk) | {"initial_cash": capital, "lot_size": 1}))
    cost = SimpleNamespace(**(vars(cfg.cost) | {"commission_rate": dec(".001425") * dec(discount),
                             "minimum_fee": minimum, "slippage_bps": slippage}))
    return evaluation_config(replace(cfg, risk=risk, cost=cost, execution=Execution("v3_odd", MAX_TICKET)), end)


@dataclass(frozen=True)
class Target:
    notional: Decimal
    reason: str
    rank: int = 999
    shares: int | None = None


class OddLotExecutor(PortfolioExecutor):
    """Views separately verified next-session odd-lot prices and retains the core step."""

    def __init__(self, cfg, market, execution_prices, *, mode="V3-A", model=ENSEMBLE):
        super().__init__(cfg, market)
        self.execution_prices = execution_prices
        self.mode_name, self.model = mode, model
        self.targets = {}
        self.peaks = {}
        self.pending_deadlines = {}
        self.exposures = []
        self.short_high_vix = 0.
        self.short_blocked = False
        self.inverse_stops = {}
        self.red_entries = []
        self.latest_ranks = {}
        self.selected = ()
        self.smoothed = {}
        self.prior_regime = None
        self.last_score_day = None
        self.stock_slots = K

    def execution_bar(self, day, symbol):
        return self.execution_prices.get((day, symbol))

    def step(self, day, signals):
        for symbol, target in list(self.targets.items()):
            action = self.market.actions.get((day, symbol))
            if action and action.shares_per_old != 1 and target.shares is not None:
                shares = target.shares // 7 if self._is_inverse_split(action) else int(
                    target.shares * action.shares_per_old)
                self.targets[symbol] = replace(target, shares=shares)
        super().step(day, signals)

    def quote(self, trade_id, symbol, day, phase, side, shares, price, reason):
        fill = super().quote(trade_id, symbol, day, phase, side, shares, price, reason)
        if side == "sell" and symbol in ETF:
            tax = (fill.gross * dec(".001")).to_integral_value(ROUND_FLOOR)
            return replace(fill, tax=tax)
        return fill

    @staticmethod
    def _is_inverse_split(action):
        return action.symbol == INVERSE and action.kind == "v3_reverse_split"

    def validate_share_change(self, day, symbol, trade, action):
        if not self._is_inverse_split(action):
            super().validate_share_change(day, symbol, trade, action)

    def apply_action(self, action, trade):
        symbol = action.symbol
        if symbol in self.peaks:
            self.peaks[symbol] *= action.reference / self.marks[symbol]
        if not self._is_inverse_split(action):
            return super().apply_action(action, trade)
        units, remainder = divmod(trade.remaining, 7)
        if remainder:
            credit = (action.fractional_price * remainder / 7).to_integral_value(ROUND_HALF_UP)
            self.receivables.append((action.fractional_pay_date, credit))
            if units:
                trade.dividends += credit
            else:
                fill = Fill(trade.entry.trade_id, symbol, action.session, "corporate", "redeem",
                            remainder, credit / remainder, ZERO, ZERO, ZERO, "fractional_cash",
                            datetime.combine(action.session, time(13, 30)))
                trade.exits.append(fill)
                self.result.fills.append(fill)
            self.event(action.session, symbol, "fractional_cash_entitlement", trade.entry.trade_id)
        trade.remaining = units
        trade.locked_shares, trade.delivery = 0, None
        self.event(action.session, symbol, "share_change", trade.entry.trade_id)
        if not units:
            del self.positions[symbol]
            self.peaks.pop(symbol, None)

    def at_open(self, day, trade, bar):
        if trade.pending is None:
            return
        if bar.open <= bar.bounds(day)[0]:
            self.event(day, trade.entry.symbol, "sell_locked_at_limit", trade.entry.trade_id)
            return
        while trade.remaining > trade.locked_shares:
            if not self.sell(day, "open", trade, bar.open, trade.pending):
                break

    def entry_peak(self, fill):
        return fill.price

    def _buy_toward(self, day, symbol, target, shares):
        trade = self.positions.get(symbol)
        if trade and trade.pending:
            return False
        if symbol not in ETF and trade is None and sum(s not in ETF for s in self.positions) >= self.stock_slots:
            self.event(day, symbol, "portfolio_limit")
            return False
        bar = self.execution_bar(day, symbol)
        while shares > 0:
            proposed = min(shares, MAX_TICKET)
            quote = self.buy_quote(day, symbol, proposed, target.reason)
            if quote is None:
                return False
            power = self.settlement.buying_power
            lo, hi = 0, proposed
            while lo < hi:
                middle = (lo + hi + 1) // 2
                candidate = self.quote(quote.trade_id, symbol, day, "open", "buy", middle, bar.open, target.reason)
                if -candidate.cash_change <= power:
                    lo = middle
                else:
                    hi = middle - 1
            if not lo:
                self.event(day, symbol, "insufficient_settled_cash", quote.trade_id)
                return False
            fill = self.quote(quote.trade_id, symbol, day, "open", "buy", lo, bar.open, target.reason)
            self.buy(fill, self.previous, self.model)
            if trade is None:
                self.peaks[symbol] = self.entry_peak(fill)
                trade = self.positions[symbol]
                if symbol == INVERSE:
                    self.red_entries.append(fill.trade_id)
                    self.short_high_vix = 0.
            shares -= lo
            if lo < proposed:
                self.event(day, symbol, "partial_settled_cash", quote.trade_id)
                return target.reason == "etf_buy_hold"
        return True

    def _complete_target(self, symbol):
        self.targets.pop(symbol, None)
        self.pending_deadlines.pop(symbol, None)

    def entries(self, day, signals, prior_marks):
        if signals:
            raise ValueError("V3 orders must be derived from the prior close")
        ordered = sorted(self.targets.items(), key=lambda item: (item[1].rank, item[0]))
        buys = []
        for symbol, target in ordered:
            trade = self.positions.get(symbol)
            if trade and trade.pending:
                continue
            bar = self.execution_bar(day, symbol)
            if bar is None:
                self.event(day, symbol, "odd_lot_bar_unavailable" if self.market.is_tradable(day, symbol)
                           else self.market.state(day, symbol))
                continue
            current = trade.remaining if trade else 0
            desired = target.shares
            if desired is None:
                continue
            if desired > current:
                # The opening quote may only reduce a close-planned buy quantity.
                desired = max(current, min(desired, int(target.notional / bar.open)))
            if desired > current:
                buys.append((symbol, target, desired - current))
            elif desired == current:
                self._complete_target(symbol)
            elif desired < current and trade and bar.open > bar.bounds(day)[0]:
                remaining = current - desired
                while remaining > 0:
                    ticket = min(remaining, MAX_TICKET, trade.remaining - trade.locked_shares)
                    if not ticket or not self.sell(day, "open", trade, bar.open, target.reason, ticket):
                        break
                    remaining -= ticket
                if remaining == 0:
                    self._complete_target(symbol)
            elif desired < current:
                self.event(day, symbol, "sell_locked_at_limit", trade.entry.trade_id)
        for symbol, target, shares in buys:
            if symbol == INVERSE and any(s != INVERSE for s in self.positions):
                self.event(day, symbol, "existing_long_exposure")
            elif symbol != INVERSE and INVERSE in self.positions:
                self.event(day, symbol, "existing_inverse_exposure")
            elif self._buy_toward(day, symbol, target, shares):
                self._complete_target(symbol)

    def _exit(self, day, symbol, reason):
        trade = self.positions[symbol]
        if trade.pending is None:
            trade.pending = reason
            self.event(day, symbol, reason + "_signal", trade.entry.trade_id)
        self._complete_target(symbol)

    def _target(self, day, symbol, notional, reason, rank=999):
        mark = self.marks.get(symbol)
        if mark is None and notional:
            self.event(day, symbol, "close_mark_unavailable")
            return
        shares = int(notional / mark) if mark and notional else 0
        self.targets[symbol] = Target(notional, reason, rank, shares)
        self.pending_deadlines[symbol] = self.sessions[day] + 3

    def after_close(self, day, state, score, atr, *, rebalance):
        if state.session != day or day != self.previous:
            raise ValueError("V3 planning requires this session's completed close")
        if score:
            self.last_score_day = day
        regime = state.regime
        changed = regime != self.prior_regime
        self.prior_regime = regime
        if regime != Regime.RED:
            self.short_blocked = False
        for symbol, trade in list(self.positions.items()):
            bar = self.market.bars.get((day, symbol))
            if bar is None:
                continue
            close = bar.close
            self.peaks[symbol] = max(self.peaks.get(symbol, close), close)
            if symbol == INVERSE:
                if isfinite(state.vix):
                    self.short_high_vix = max(self.short_high_vix, state.vix)
                stop = squeeze_signal(state, self.short_high_vix, close, self.peaks[symbol])
                if stop:
                    self.short_blocked = True
                    self.inverse_stops.setdefault(trade.entry.trade_id, stop)
                    self._exit(day, symbol, stop)
            elif symbol != CORE and isfinite(atr.get(symbol, float("nan"))):
                if close <= close_stop(self.peaks[symbol], close, dec(atr[symbol])):
                    self._exit(day, symbol, "stock_catastrophe")
                    self.selected = tuple(s for s in self.selected if s != symbol)

        if rebalance and score:
            self.smoothed = smooth_scores(score, self.smoothed, ALPHA)
            eligible = sorted((s for s in self.smoothed if s not in ETF), key=lambda s: (-self.smoothed[s], s))
            self.latest_ranks = {symbol: i for i, symbol in enumerate(eligible, 1)}
            retained = [s for s in eligible[:K_EXIT] if s in self.positions and not self.positions[s].pending]
            self.selected = tuple((retained + [s for s in eligible[:K] if s not in retained])[:K])
        elif changed and not self.selected and score:
            self.selected = tuple(sorted(score, key=lambda s: (-score[s], s))[:K])

        for symbol in tuple(self.targets):
            if self.sessions[day] >= self.pending_deadlines[symbol] or changed or (rebalance and symbol not in ETF):
                del self.targets[symbol]
                del self.pending_deadlines[symbol]

        net = self.result.equity[-1].equity
        if net <= 0:
            raise ValueError("Non-positive NAV in unlevered V3 replay")
        stock_weight = {Regime.GREEN: GREEN, Regime.YELLOW: YELLOW, Regime.RED: ZERO}[regime]
        for symbol in tuple(self.positions):
            if ((symbol == CORE and regime != Regime.GREEN) or
                    (symbol == INVERSE and regime != Regime.RED) or
                    (symbol not in ETF and (regime == Regime.RED or rebalance and score and symbol not in self.selected))):
                self._exit(day, symbol, "regime_exit" if changed else "rank_or_risk_exit")
        if stock_weight and self.selected and (changed or rebalance and score):
            # Budget four slots; filters and rounding leave residual capacity for the core sleeve.
            weight = min(STOCK_CAP, stock_weight / K)
            for symbol in self.selected:
                if symbol not in self.positions or self.positions[symbol].pending is None:
                    self._target(day, symbol, net * weight, "stock_target", self.latest_ranks.get(symbol, 99))
        if regime == Regime.GREEN and self.mode_name in {"V3-B", "V3-C"}:
            stocks = set(self.positions) | set(self.targets)
            stock_value = sum((self.targets[s].notional if s in self.targets else
                               self.positions[s].remaining * self.marks[s] for s in stocks if s not in ETF), ZERO)
            core_target = max(ZERO, net * GREEN - stock_value)
            current_core = self.positions[CORE].remaining * self.marks[CORE] if CORE in self.positions else ZERO
            # Keep 5% unallocated; trim when stock orders need the budget or exposure exceeds 98%.
            trim = core_target < current_core and (
                any(s not in ETF for s in self.targets) or stock_value + current_core > net * dec(".98"))
            if trim or core_target > current_core:
                self._target(day, CORE, core_target, "core_park", 200)
        if (regime == Regime.RED and self.mode_name == "V3-C" and not self.short_blocked
                and INVERSE not in self.positions and (changed or not self.targets.get(INVERSE))):
            self._target(day, INVERSE, net * HEDGE, "red_hedge", 300)

    def record_exposure(self, day):
        nav = self.result.equity[-1].equity
        values = {symbol: trade.remaining * self.marks[symbol] for symbol, trade in self.positions.items()}
        self.exposures.append((day, float(sum((v for s, v in values.items() if s != INVERSE), ZERO) / nav),
                               float(values.get(INVERSE, ZERO) / nav), self.prior_regime))


def replay(cfg, market, execution_prices, states, scores, atr, start, end, *, mode, model, anchor):
    executor = OddLotExecutor(cfg, market, execution_prices, mode=mode, model=model)
    offset = market.calendar.index(anchor)
    for day in market.calendar:
        if start <= day <= end:
            index = executor.sessions[day]
            executor.step(day, [])
            executor.record_exposure(day)
            executor.after_close(day, states[day], scores.get(day), atr.get(day, {}),
                                 rebalance=(index - offset) % CADENCE == 0)
    return executor
