"""Point-in-time Momentum–VCP entries and the A2, B2 and C2 exit policies."""

from collections import defaultdict, deque
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from decimal import Decimal
from math import ceil, sqrt
from types import SimpleNamespace

from twquant.config import DEVELOPMENT_START, HOLDOUT
from twquant.engine import EntryLevels, Signal
from twquant.market import dec, price_on_tick
from twquant.strategy import MovingAverage, active_liquid_symbols, point_in_time_bars

MODES = ("A2", "B2", "C2")
RISK_FRACTION = dec("0.0125")
MAX_POSITIONS = 7
COST_BUFFER = dec("0.006")
RS_FRACTION = 0.35


def v2_portfolio(cfg):
    return replace(cfg, risk=SimpleNamespace(**(vars(cfg.risk) | {
        "risk_fraction": RISK_FRACTION, "max_positions": MAX_POSITIONS,
    })))


@dataclass(frozen=True)
class CloseIndicators:
    atr: Decimal
    ema: Decimal


@dataclass(frozen=True)
class Setup:
    as_of: datetime
    closing: float
    sma50: float
    sma150: float
    prior_sma150: float
    contraction: bool
    prior_high: float
    volume_ratio: float
    institutional: int | None
    turnover: Decimal
    setup_low: Decimal


@dataclass
class VCPInputs:
    signals: dict[date, list[Signal]]
    ranks: dict[tuple[date, str], tuple[int, int, float]]
    close_indicators: dict[tuple[date, str], CloseIndicators]
    institutional_unknown: int


def percentile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    return ordered[lower] + (ordered[ceil(position)] - ordered[lower]) * (position - lower)


def average_of(window):
    return None if None in window else sum(window) / len(window)


def regime_sessions(cfg, market, days):
    ema = MovingAverage(60, 2 / 61)
    favorable = set()
    for day in days:
        published = datetime.combine(day, cfg.data.index_ready)
        as_of = datetime.combine(day, cfg.signal.decision_time)
        close = market.benchmark.get(day)
        if close is not None and close > 0 and published <= as_of:
            average = ema.update(float(close))
            if average is not None and float(close) > average:
                favorable.add(day)
    return favorable


def symbol_setups(cfg, market, symbol, days, eligible, returns, close_indicators, setups):
    prices = deque(maxlen=150)
    sma_series = deque(maxlen=21)
    highs = deque(maxlen=20)
    lows = deque(maxlen=11)
    volumes, turnover = deque(maxlen=20), deque(maxlen=20)
    widths, flows = deque(maxlen=60), deque(maxlen=5)
    atr5, atr14, atr20 = (MovingAverage(n, 1 / n) for n in (5, 14, 20))
    ema20 = MovingAverage(20, 2 / 21)
    previous = None
    for day, as_of, bar, scale in point_in_time_bars(market, symbol, days, cfg.signal.decision_time):
        key = day, symbol
        flow = market.flows.get(key)
        flows.append(flow.foreign + flow.trust if flow is not None and flow.available_at <= as_of else None)
        prior_high = max(highs) if len(highs) == 20 and None not in highs else None
        lag = prices[-60] if len(prices) >= 60 else None
        if bar is None:
            for window in (prices, sma_series, highs, lows, volumes, turnover, widths):
                window.append(None)
            continue

        high, low, close = (float(price * scale) for price in (bar.high, bar.low, bar.close))
        true_range = max(high - low, abs(high - previous), abs(low - previous)) if previous else high - low
        previous = close
        short_atr, fixed_atr, long_atr = (average.update(true_range) for average in (atr5, atr14, atr20))
        ema = ema20.update(close)
        if fixed_atr is not None and ema is not None:
            close_indicators[key] = CloseIndicators(dec(fixed_atr) / scale, dec(ema) / scale)

        prices.append(close)
        highs.append(high)
        lows.append(bar.low * scale)
        volumes.append(bar.volume)
        turnover.append(bar.turnover)
        last20 = list(prices)[-20:]
        mean20 = average_of(last20) if len(last20) == 20 else None
        width = (4 * sqrt(sum((v - mean20) ** 2 for v in last20) / 20) / mean20
                 if mean20 is not None else None)
        widths.append(width)
        now150 = average_of(prices) if len(prices) == 150 else None
        sma_series.append(now150)

        liquid = symbol in eligible.get(day, ())
        if liquid and lag is not None:
            returns[day].append((close / lag - 1, symbol))
        if not liquid or len(sma_series) < 21 or sma_series[0] is None or now150 is None:
            continue
        if (prior_high is None or len(lows) < 11 or None in lows or len(volumes) < 20
                or None in volumes or fixed_atr is None or fixed_atr <= 0):
            continue
        contraction = (short_atr / long_atr < 0.85 if long_atr and short_atr is not None else False)
        if len(widths) == 60 and None not in widths:
            contraction |= width < percentile(widths, 0.45)
        institutional = sum(flows) if len(flows) == 5 and None not in flows else None
        setups[key] = Setup(
            as_of, close, average_of(list(prices)[-50:]), now150, sma_series[0], contraction,
            prior_high, bar.volume / average_of(volumes), institutional,
            sum(turnover) / len(turnover), min(lows) / scale,
        )


def build_vcp_inputs(cfg, market, universe):
    days = tuple(d for d in market.calendar if DEVELOPMENT_START <= d < HOLDOUT)
    liquid = active_liquid_symbols(cfg, market, universe)
    favorable = regime_sessions(cfg, market, days)
    close, setups, returns = {}, {}, defaultdict(list)
    for symbol in market.symbols:
        symbol_setups(cfg, market, symbol, days, liquid, returns, close, setups)
    ranks, signals = {}, {}
    unknown = 0
    for day, ranked in sorted(returns.items()):
        cutoff = ceil(len(ranked) * RS_FRACTION)
        for rank, (strength, symbol) in enumerate(sorted(ranked, key=lambda v: (-v[0], v[1])), 1):
            key = day, symbol
            ranks[key] = (rank, len(ranked), strength)
            row = setups.get(key)
            if day not in favorable or rank > cutoff or row is None:
                continue
            if (row.closing > row.sma50 > row.sma150 > row.prior_sma150
                    and row.contraction and row.closing > row.prior_high and row.volume_ratio > 1.25
                    and (row.institutional is None or row.institutional >= 0)):
                signal = Signal(symbol, row.as_of, close[key].atr, row.turnover, "momentum_vcp_breakout",
                                model="momentum-vcp-v2", setup_low=row.setup_low)
                signals.setdefault(day, []).append(signal)
                unknown += row.institutional is None
    return VCPInputs(signals, ranks, close, unknown)


def split_lots(lots):
    if lots < 1:
        raise ValueError("An exit plan requires a position")
    if lots == 1:
        return 0, 0, 1
    if lots == 2:
        return 1, 0, 1
    first = lots // 3
    return first, first, lots - 2 * first


@dataclass
class MomentumPosition:
    risk: Decimal
    highest: Decimal
    lot: int
    tp2_shares: int = 0
    c2: bool = False
    activated: bool = False
    first_taken: bool = False
    stale_checked: bool = False
    stop_kind: str = "stop"
    entry_lots: int = 0


class MomentumExit:
    def __init__(self, mode, close_indicators):
        if mode not in MODES:
            raise ValueError(f"Unknown V2 exit policy: {mode}")
        self.mode = mode
        self.close_indicators = close_indicators

    def entry_levels(self, signal, entry, scale):
        if signal.setup_low is None:
            raise ValueError("V2 requires the point-in-time setup low")
        raw = max(2 * signal.atr * scale, entry - signal.setup_low * scale)
        if raw / entry < dec("0.03"):
            return None
        risk = min(raw, entry * dec("0.08"))
        stop = price_on_tick(entry - risk, up=True)
        first = price_on_tick(entry + 2 * risk, up=True) if self.mode == "B2" else None
        second = price_on_tick(entry + 3 * risk, up=True) if self.mode in {"A2", "B2"} else None
        return EntryLevels(stop, risk, first, second)

    def risk_with_cost_buffer(self, entry, risk):
        return risk + entry * COST_BUFFER

    def on_entry(self, executor, trade):
        lot = executor.cfg.risk.lot_size
        lots = trade.entry.shares // lot
        state = MomentumPosition(trade.risk_unit, trade.entry.price, lot,
                                 c2=self.mode == "C2", entry_lots=lots)
        trade.exit_state = state
        trade.max_sessions = 60 if self.mode == "A2" else 80
        if self.mode != "B2":
            return
        tranche1, tranche2, _ = split_lots(lots)
        trade.tp1_shares = tranche1 * lot
        trade.tp1_fraction = dec(tranche1) / lots
        state.tp2_shares = tranche2 * lot
        if not tranche2:
            trade.target2 = trade.final_target = None
        if not tranche1:
            trade.target1 = trade.first_target = None
            state.c2 = True
        if lots < 3:
            reason = "b2_one_lot_c2_fallback" if lots == 1 else "b2_two_lot_tp1_runner"
            executor.event(trade.entry.session, trade.entry.symbol, reason, trade.entry.trade_id)

    def on_action(self, trade, scale, share_factor):
        state = trade.exit_state
        state.risk *= scale
        state.highest *= scale
        state.tp2_shares = int(state.tp2_shares * share_factor)

    def stop_reason(self, trade, *, gap=False):
        kind = trade.exit_state.stop_kind
        return kind + "_gap" if gap else kind

    def arm_breakeven(self, executor, day, phase, trade, bar):
        protective = price_on_tick(trade.anchor * (1 + COST_BUFFER), up=True)
        if protective <= trade.stop:
            return
        trade.stop = trade.next_stop = protective
        trade.exit_state.stop_kind = "breakeven_stop"
        # With only daily OHLC, a post-activation pullback is feasible. Use the
        # conservative path on this bar before crediting a later profit target.
        if phase == "intraday" and bar.low <= protective:
            lower, _ = bar.bounds(day)
            executor.observe(trade, protective)
            executor.stop_order(day, phase, trade, protective, lower, "breakeven_stop")

    def partial(self, executor, day, phase, trade, level, price, quota, reason):
        state = trade.exit_state
        # Where a corporate action has changed shares, preserve at least one
        # tradable lot for the runner before admitting another partial sale.
        shares = min(quota, max(0, trade.remaining - state.lot)) // state.lot * state.lot
        if shares < state.lot:
            executor.event(day, trade.entry.symbol, "b2_partial_below_lot", trade.entry.trade_id)
            return 0, False
        before = trade.remaining
        executor.sell(day, phase, trade, price if phase == "open" else level, reason, shares)
        filled = before - trade.remaining
        if filled:
            executor.observe(trade, price if phase == "open" else level)
        return quota - filled, bool(filled)

    def on_targets(self, executor, day, phase, trade, bar):
        state = trade.exit_state
        price = bar.open if phase == "open" else bar.high
        if self.mode == "A2":
            if price >= trade.target2:
                fill = price if phase == "open" else trade.target2
                executor.observe(trade, fill)
                executor.sell(day, phase, trade, fill, "target")
            return
        if state.c2:
            if not state.activated and price >= trade.anchor + dec("1.5") * state.risk:
                state.activated = True
                executor.observe(trade, price if phase == "open" else trade.anchor + dec("1.5") * state.risk)
                self.arm_breakeven(executor, day, phase, trade, bar)
            return

        if trade.target1 is not None and price >= trade.target1:
            trade.tp1_shares, filled = self.partial(
                executor, day, phase, trade, trade.target1, price, trade.tp1_shares, "tp1",
            )
            if trade.tp1_shares < state.lot:
                trade.target1 = None
            if filled and not state.first_taken:
                state.first_taken = True
                self.arm_breakeven(executor, day, phase, trade, bar)
        if (trade.remaining and not trade.pending and trade.target1 is None
                and trade.target2 is not None and price >= trade.target2):
            state.tp2_shares, _ = self.partial(
                executor, day, phase, trade, trade.target2, price, state.tp2_shares, "tp2",
            )
            if state.tp2_shares < state.lot:
                trade.target2 = None

    def on_close(self, trade, day, bar):
        if bar.available_at is None or bar.available_at > datetime.combine(day, time(21, 30)):
            return
        state = trade.exit_state
        state.highest = max(state.highest, bar.high)
        if trade.sessions >= 15 and not state.stale_checked:
            state.stale_checked = True
            if not state.first_taken and bar.close < trade.anchor + dec("0.5") * state.risk:
                trade.pending = "stale_exit"
                return
        b2_runner = self.mode == "B2" and not state.c2 and trade.target1 is None and trade.target2 is None
        daily = self.close_indicators.get((day, trade.entry.symbol))
        if daily is None:
            return
        if b2_runner and bar.close < daily.ema:
            trade.pending = "ema_exit"
        elif b2_runner or (state.c2 and state.activated):
            proposed = price_on_tick(state.highest - 3 * daily.atr, up=True)
            if proposed > trade.next_stop:
                trade.next_stop = proposed
                state.stop_kind = "trailing_stop"
