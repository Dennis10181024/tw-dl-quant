"""Causal features and the replaceable trend-pullback entry policy."""

from collections import deque
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from statistics import mean

from .config import HOLDOUT, Config
from .engine import Signal
from .market import Market, dec

FEATURES = (
    "open_to_prior_close", "high_to_prior_close", "low_to_prior_close",
    "close_to_prior_close", "log_volume", "log_turnover", "foreign_net_to_volume",
    "trust_net_to_volume", "dealer_net_to_volume", "close_to_ema_fast",
    "ema_fast_to_slow", "atr_to_close", "rsi", "index_daily_return", "index_to_sma20",
)


@dataclass(frozen=True)
class Features:
    symbol: str
    as_of: datetime
    adjusted_ohlc: tuple[float, float, float, float]
    scale: Decimal
    closing: float
    opening: float
    low: float
    prior_close: float
    ema_fast: float
    ema_slow: float
    atr_raw: Decimal
    turnover: Decimal
    foreign_net: int | None
    trust_net: int | None
    values: dict[str, float]


class MovingAverage:
    def __init__(self, length, alpha):
        self.length = length
        self.alpha = alpha
        self.history = []
        self.value = None

    def update(self, value):
        if self.value is None:
            self.history.append(value)
            if len(self.history) == self.length:
                self.value = mean(self.history)
        else:
            self.value += self.alpha * (value - self.value)
        return self.value


def point_in_time_bars(market, symbol, days, decision_time):
    """Forward-chain effective events, equivalent to rebasing history at each cutoff."""
    scale, anchor = dec(1), None
    for day in days:
        as_of = datetime.combine(day, decision_time)
        key = day, symbol
        action = market.actions.get(key)
        if action and anchor is not None:
            scale *= anchor / action.reference
            anchor = action.reference
        bar = market.bars.get(key)
        if bar is not None and bar.available_at is not None and bar.available_at <= as_of:
            anchor = bar.close
            yield day, as_of, bar, scale
        else:
            yield day, as_of, None, scale


def build_features(cfg: Config, market: Market) -> dict[tuple[date, str], Features]:
    from math import log1p

    s = cfg.signal
    index_history = deque(maxlen=20)
    index_features = {}
    days = tuple(day for day in market.calendar if day < HOLDOUT)
    for day in days:
        as_of = datetime.combine(day, s.decision_time)
        value = market.index.get(day)
        if value is None or value[1] > as_of or value[0] <= 0:
            index_history.clear()
            continue
        close = float(value[0])
        prior = index_history[-1] if index_history else None
        index_history.append(close)
        if prior is not None and len(index_history) == index_history.maxlen:
            index_features[day] = (close / prior - 1, close / mean(index_history) - 1)

    rows = {}
    for symbol in market.symbols:
        fast = MovingAverage(s.ema_fast, 2 / (s.ema_fast + 1))
        slow = MovingAverage(s.ema_slow, 2 / (s.ema_slow + 1))
        atr = MovingAverage(s.atr_period, 1 / s.atr_period)
        gain = MovingAverage(s.rsi_period, 1 / s.rsi_period)
        loss = MovingAverage(s.rsi_period, 1 / s.rsi_period)
        turnover_window = deque(maxlen=s.liquidity_days)
        flow_window = deque(maxlen=s.flow_days)
        prior = None
        for day, as_of, bar, scale in point_in_time_bars(market, symbol, days, s.decision_time):
            key = day, symbol
            flow = market.flows.get(key)
            if bar is None:
                turnover_window.clear()
                flow_window.clear()
                continue
            if flow is not None and flow.available_at > as_of:
                flow = None
            turnover_window.append(bar.turnover)
            flow_window.append(flow)
            o, h, l, c = (float(price * scale) for price in (bar.open, bar.high, bar.low, bar.close))
            last, prior = prior, c
            ema_fast, ema_slow = fast.update(c), slow.update(c)
            current_atr = atr.update(max(h - l, abs(h - last), abs(l - last)) if last else h - l)
            if last is None:
                continue
            g, b = gain.update(max(c - last, 0)), loss.update(max(last - c, 0))
            if None in (ema_fast, ema_slow, current_atr, g, b) or not current_atr:
                continue
            if len(turnover_window) < s.liquidity_days:
                continue
            foreign, trust = None, None
            if len(flow_window) == s.flow_days and all(f is not None for f in flow_window):
                foreign = sum(f.foreign for f in flow_window)
                trust = sum(f.trust for f in flow_window)
            values = dict(
                open_to_prior_close=o / last - 1, high_to_prior_close=h / last - 1,
                low_to_prior_close=l / last - 1, close_to_prior_close=c / last - 1,
                log_volume=log1p(bar.volume), log_turnover=log1p(float(bar.turnover)),
                close_to_ema_fast=c / ema_fast - 1, ema_fast_to_slow=ema_fast / ema_slow - 1,
                atr_to_close=current_atr / c, rsi=100 * g / (g + b) if g + b else 50.0,
            )
            if flow:
                values.update(foreign_net_to_volume=flow.foreign / bar.volume,
                              trust_net_to_volume=flow.trust / bar.volume,
                              dealer_net_to_volume=flow.dealer / bar.volume)
            if day in index_features:
                values["index_daily_return"], values["index_to_sma20"] = index_features[day]
            rows[key] = Features(symbol, as_of, (o, h, l, c), scale, c, o, l, last, ema_fast,
                                 ema_slow, dec(current_atr) / scale, mean(turnover_window),
                                 foreign, trust, values)
    return rows


def active_liquid_symbols(cfg, market, universe):
    window = {symbol: deque(maxlen=20) for symbol in market.symbols}
    daily = {}
    for day in market.calendar:
        if day >= HOLDOUT:
            break
        as_of = datetime.combine(day, cfg.signal.decision_time)
        ranks = []
        for symbol in market.symbols:
            bar = market.bars.get((day, symbol))
            history = window[symbol]
            if bar is None or bar.available_at is None or bar.available_at > as_of:
                history.clear()
                continue
            history.append(bar.turnover)
            if len(history) == 20 and bar.close >= universe["min_price"] and market.available(as_of, symbol):
                average = mean(history)
                if average >= universe["min_turnover_20"]:
                    ranks.append((-average, symbol))
        daily[day] = {symbol for _, symbol in sorted(ranks)[:universe["max_active"]]}
    return daily


def trend_pullback(cfg: Config, market: Market, features: dict, universe=None) -> dict[date, list[Signal]]:
    conditions = cfg.signal
    signals = {}
    eligible = active_liquid_symbols(cfg, market, universe) if universe else None
    for (day, symbol), row in sorted(features.items()):
        if eligible is not None and symbol not in eligible.get(day, ()):
            continue
        pullback = conditions.pullback_atr * float(row.atr_raw * row.scale)
        if (market.available(row.as_of, symbol)
                and row.closing > row.ema_fast > row.ema_slow
                and abs(row.low - row.ema_fast) <= pullback
                and row.closing > max(row.opening, row.prior_close)
                and row.turnover >= conditions.min_turnover
                and row.foreign_net is not None and row.foreign_net > conditions.min_foreign_net
                and row.trust_net is not None and row.trust_net > conditions.min_trust_net):
            signal = Signal(symbol, row.as_of, row.atr_raw, row.turnover, "trend_pullback_foreign_trust")
            signals.setdefault(day, []).append(signal)
    return signals
