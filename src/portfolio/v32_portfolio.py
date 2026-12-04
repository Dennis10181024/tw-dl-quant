"""V3.2 long-only allocation and dated odd-lot replay on the shared T+2 ledger."""

from collections import deque
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from math import isfinite
from types import SimpleNamespace

from portfolio.topk_vol_managed import smooth_scores
from portfolio.v3_odd_lot_engine import CORE, INVERSE, OddLotExecutor, odd_config
from twquant.market import ZERO, dec, price_on_tick


CATHAY_DISCOUNT, CATHAY_MINIMUM = .28, 1
CADENCE, ALPHA = 60, .5
BAND, SWEEP = dec(".06"), dec(".08")
CORE_WEIGHT, ACTIVE_WEIGHT, BEAR_WEIGHT = map(dec, (".50", ".95", ".35"))
ENSEMBLE = "ENS3_v32"
MODES = tuple(f"V3.2-{allocation}-{governor}" for allocation in ("CoreSat", "FullActive")
              for governor in ("SlowBear", "AlwaysOn"))


class Regime(StrEnum):
    BULL = "BULL"
    BEAR = "BEAR_DEFENSE"


@dataclass(frozen=True)
class MarketClose:
    session: date
    taiex: float
    sma200: float | None
    below: int
    above: int
    regime: Regime


def slow_bear(closes):
    window = deque(maxlen=200)
    states = {}
    below = above = 0
    regime = Regime.BULL
    for day, close in sorted(closes.items()):
        close = float(close)
        window.append(close)
        sma = sum(window) / 200 if len(window) == 200 and all(map(isfinite, window)) else None
        below = below + 1 if sma is not None and close < sma else 0
        above = above + 1 if sma is not None and close > sma else 0
        if below >= 5:
            regime = Regime.BEAR
        elif above >= 3:
            regime = Regime.BULL
        states[day] = MarketClose(day, close, sma, below, above, regime)
    return states


def scheduled_rebalance(index, anchor):
    return index >= anchor and (index - anchor) % CADENCE == 0


def cathay_config(cfg, end, capital, slippage=25, *, discount=CATHAY_DISCOUNT, minimum=CATHAY_MINIMUM):
    cost = SimpleNamespace(**(vars(cfg.cost) | {"sell_tax_rate": dec(".003")}))
    return odd_config(replace(cfg, cost=cost), end, capital, slippage, minimum, discount)


def catastrophe_stop(peak, close, atr):
    threshold = peak * (1 - max(dec(".20"), 5 * atr / close))
    return price_on_tick(threshold) if threshold > 0 else None


def time_to_recovery(equity):
    """Deepest drawdown. Recovery requires a close strictly above its prior peak."""
    if not equity:
        raise ValueError("Recovery requires a daily equity curve")
    peak = prior_peak = trough = 0
    deepest = ZERO
    for i, row in enumerate(equity):
        if row.equity > equity[peak].equity:
            peak = i
        drawdown = 1 - row.equity / equity[peak].equity
        if drawdown > deepest:
            deepest, prior_peak, trough = drawdown, peak, i
    recovery = next((i for i in range(trough + 1, len(equity))
                     if equity[i].equity > equity[prior_peak].equity), None) if deepest else trough
    elapsed = recovery if recovery is not None else len(equity) - 1
    return {"peak": equity[prior_peak].session.isoformat(), "trough": equity[trough].session.isoformat(),
            "recovered": equity[recovery].session.isoformat() if recovery is not None else None,
            "trading_days": recovery - trough if recovery is not None else None,
            "calendar_days": (equity[recovery].session - equity[trough].session).days if recovery is not None else None,
            "observed_trading_days": elapsed - trough,
            "observed_calendar_days": (equity[elapsed].session - equity[trough].session).days}


class V32Executor(OddLotExecutor):
    def __init__(self, cfg, market, execution_prices, *, mode, model=ENSEMBLE, allow_core=True, throttle=False):
        if mode not in MODES:
            raise ValueError(f"Unknown V3.2 mode {mode}")
        super().__init__(cfg, market, execution_prices, mode=mode, model=model)
        self.core_sat = "-CoreSat-" in mode
        self.always_on = mode.endswith("-AlwaysOn")
        self.allow_core = allow_core
        self.throttle = throttle
        self.high_water = dec(cfg.risk.initial_cash)
        self.throttled_days = 0
        if self.core_sat:
            self.stock_slots, self.exit_rank, self.stock_cap = 3, 9, dec(".25")
        elif cfg.risk.initial_cash <= 10_000:
            self.stock_slots, self.exit_rank, self.stock_cap = 4, 12, dec(".32")
        else:
            self.stock_slots, self.exit_rank, self.stock_cap = 5, 15, dec(".25")

    def entry_peak(self, fill):
        # The opening fill is not a close observation.
        return ZERO

    def value(self, symbol):
        trade = self.positions.get(symbol)
        return trade.remaining * self.marks[symbol] if trade else ZERO

    def targets_for(self, allowed, bear):
        stocks, core = (CORE_WEIGHT, CORE_WEIGHT) if self.core_sat else (ACTIVE_WEIGHT, ZERO)
        if bear:
            stocks, core = (ZERO, BEAR_WEIGHT) if self.core_sat and self.allow_core else (BEAR_WEIGHT, ZERO)
        weight = min(self.stock_cap, stocks / self.stock_slots)
        return {s: weight for s in allowed if weight}, core if self.allow_core else ZERO

    def _set_weight(self, day, symbol, weight, nav, reason, priority, *, force=False, risk_scale=1):
        exposure = self.value(symbol)
        amount = weight * nav
        if risk_scale < 1 and amount > exposure:
            amount = max(exposure, amount * risk_scale)
        cap_breached = symbol != CORE and exposure > self.stock_cap * nav
        if (force or cap_breached or not exposure or abs(amount - exposure) >= nav * BAND):
            target = self.targets.get(symbol)
            if (target is None or target.notional != amount) and (amount or exposure):
                self._target(day, symbol, amount, reason, priority)
        return self.targets[symbol].notional if symbol in self.targets else exposure

    def after_close(self, day, state, score, atr, *, rebalance, above_sma120=frozenset()):
        if state.session != day or day != self.previous:
            raise ValueError("V3.2 requires the completed close before order planning")
        regime = Regime.BULL if self.always_on else state.regime
        changed = regime != self.prior_regime
        self.prior_regime = regime
        bear = regime == Regime.BEAR
        nav = self.result.equity[-1].equity
        self.high_water = max(self.high_water, nav)
        risk_scale = dec(".50") if self.throttle and nav <= self.high_water * dec(".82") else 1
        self.throttled_days += risk_scale < 1
        for symbol in tuple(self.targets):
            if changed or rebalance or self.sessions[day] >= self.pending_deadlines[symbol]:
                self._complete_target(symbol)
        for symbol, trade in list(self.positions.items()):
            if symbol in (CORE, INVERSE) or (bar := self.market.bars.get((day, symbol))) is None:
                continue
            self.peaks[symbol] = max(self.peaks.get(symbol, bar.close), bar.close)
            volatility = atr.get(symbol)
            if volatility is not None and isfinite(volatility):
                stop = catastrophe_stop(self.peaks[symbol], bar.close, dec(volatility))
                if stop is not None and bar.close <= stop:
                    self._exit(day, symbol, "stock_catastrophe")
                    self.selected = tuple(s for s in self.selected if s != symbol)

        if score and (rebalance or changed):
            if rebalance or not self.smoothed:
                self.smoothed = smooth_scores({s: v for s, v in score.items() if s not in (CORE, INVERSE)},
                                              self.smoothed, ALPHA)
                self.last_score_day = day
            ranked = sorted(self.smoothed, key=lambda s: (-self.smoothed[s], s))
            as_of = datetime.combine(day, self.cfg.signal.decision_time)
            eligible = [s for s in ranked if s in score and (not bear or s in above_sma120)
                        and self.market.available(as_of, s)
                        and (s not in self.positions or self.positions[s].pending is None)]
            self.latest_ranks = {s: rank for rank, s in enumerate(eligible, 1)}
            keep = [s for s in eligible[:self.exit_rank] if s in self.positions]
            self.selected = tuple((keep + [s for s in eligible if s not in keep])[:self.stock_slots])
        if bear:
            self.selected = tuple(s for s in self.selected if s in above_sma120)
        weights, core = self.targets_for(self.selected, bear)
        for symbol in tuple(self.positions):
            if symbol != CORE and symbol not in weights:
                self._exit(day, symbol, "slow_bear_exit" if bear else "rank_exit")
        for symbol in tuple(self.targets):
            if symbol != CORE and symbol not in weights:
                self._complete_target(symbol)
        if changed or rebalance:
            for symbol, weight in weights.items():
                if symbol not in self.positions or self.positions[symbol].pending is None:
                    self._set_weight(day, symbol, weight, nav, "stock_target", self.latest_ranks.get(symbol, 99),
                                     force=changed, risk_scale=risk_scale)
        if not self.allow_core:
            return
        if self.core_sat:
            if changed or rebalance or self.value(CORE) < nav * (core - BAND):
                self._set_weight(day, CORE, core, nav, "core_target", 0, force=changed, risk_scale=risk_scale)
            return
        names = set(weights) | (set(self.positions) - {CORE})
        stock_value = sum((self.targets[s].shares * self.marks.get(s, ZERO) if s in self.targets else self.value(s)
                           for s in names), ZERO)
        total_target = BEAR_WEIGHT if bear else ACTIVE_WEIGHT
        parked = max(ZERO, total_target - stock_value / nav)
        current = self.value(CORE) / nav
        idle = 1 - stock_value / nav - current
        trim = current > parked and ((rebalance and (current - parked >= BAND or not parked)) or bear)
        sweep = parked > current and (not current or parked - current >= BAND) and (bear or idle > SWEEP)
        if changed or trim or sweep:
            self._set_weight(day, CORE, parked, nav, "beta_park", 500, force=True, risk_scale=risk_scale)


def replay(cfg, market, prices, states, scores, atr, sma120, start, end, *, mode, anchor,
           model=ENSEMBLE, allow_core=True, throttle=False):
    executor = V32Executor(cfg, market, prices, mode=mode, model=model, allow_core=allow_core, throttle=throttle)
    previous_score = None
    started = False
    day_scores = iter(sorted(scores.items()))
    pending = next(day_scores, None)
    for day in market.calendar:
        if day > end:
            break
        while pending and pending[0] <= day:
            previous_score = pending[1]
            pending = next(day_scores, None)
        if day < start:
            continue
        executor.step(day, [])
        executor.record_exposure(day)
        if previous_score is None:
            continue
        rebalance = not started or scheduled_rebalance(executor.sessions[day], anchor)
        executor.after_close(day, states[day], previous_score, atr.get(day, {}), rebalance=rebalance,
                             above_sma120=sma120.get(day, frozenset()))
        started = started or rebalance
    return executor
