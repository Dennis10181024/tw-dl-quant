"""Compute V3's point-in-time market state from the exchange session calendar."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from math import isfinite, sqrt

import numpy as np
import pandas as pd


class Regime(StrEnum):
    GREEN = "GREEN"
    YELLOW = "YELLOW"
    RED = "RED"


@dataclass(frozen=True)
class MarketClose:
    session: date
    taiex: float
    sma20: float
    sma200: float
    sma60_falling: bool
    vix: float
    vix_pct: float
    vix_spike: float
    pc_oi_ratio: float
    pc_smooth: float
    pc_pct: float
    realized_vol_pct: float
    source: str
    regime: Regime
    cooldown: int


def trailing_percentile(values, *, minimum=200):
    """Use up to 252 exchange sessions, including today, with mid-ranks for ties."""
    def percentile(window):
        current = window[-1]
        if not isfinite(current):
            return np.nan
        return ((window < current).sum() + .5 * (window == current).sum()) / np.isfinite(window).sum()

    return values.rolling(252, min_periods=minimum).apply(percentile, raw=True)


def transition(previous, cooldown, *, bear, risk_pct, caution):
    if bear or risk_pct >= .95:
        return Regime.RED, 0
    if caution:
        return Regime.YELLOW, 0
    if previous == Regime.GREEN:
        return previous, 0
    cooldown = cooldown + 1 if risk_pct < .75 else 0
    return (Regime.GREEN, 0) if cooldown >= 5 else (previous, cooldown)


def market_states(index, macro):
    """Evaluate after close; consumers may submit these decisions for the next session."""
    calendar = list(index)
    if sorted(set(calendar)) != calendar:
        raise ValueError("Regime calculation requires unique increasing exchange dates")
    price = pd.Series(index, dtype=float)
    if price.isna().any() or not np.isfinite(price).all() or (price <= 0).any():
        raise ValueError("Invalid TAIEX close")
    risk = pd.DataFrame.from_dict(macro, orient="index").reindex(index=calendar, columns=["vix", "pc_oi_ratio"])
    risk = risk.astype(float)
    risk = risk.where(np.isfinite(risk) & (risk > 0))
    sma20 = price.rolling(20).mean()
    sma60 = price.rolling(60).mean()
    sma200 = price.rolling(200).mean()
    fall = sma60 < sma60.shift(10)
    vix_pct = trailing_percentile(risk.vix)
    spike = risk.vix / risk.vix.rolling(20).mean() - 1
    pc_smooth = risk.pc_oi_ratio.ewm(span=5, min_periods=5, adjust=False, ignore_na=True).mean()
    pc_smooth = pc_smooth.where(risk.pc_oi_ratio.notna())
    pc_pct = trailing_percentile(pc_smooth)
    rv20 = price.pct_change().rolling(20).std() * sqrt(252)
    rv_pct = trailing_percentile(rv20)
    regime, count = Regime.GREEN, 0
    states = {}
    for day in calendar:
        taiex = float(price[day])
        slower = float(sma200[day])
        bear = taiex <= slower and bool(fall[day])
        has_macro = all(isfinite(x) for x in (vix_pct[day], pc_pct[day], spike[day]))
        risk_pct = float(vix_pct[day] if has_macro else rv_pct[day])
        if has_macro:
            caution = (risk_pct >= .85 or spike[day] >= .25) and pc_pct[day] <= .35
        else:
            caution = risk_pct >= .85
        regime, count = transition(regime, count, bear=bear, risk_pct=risk_pct, caution=caution)
        states[day] = MarketClose(day, taiex, float(sma20[day]), slower, bool(fall[day]),
                                  float(risk.vix[day]), float(vix_pct[day]), float(spike[day]),
                                  float(risk.pc_oi_ratio[day]), float(pc_smooth[day]), float(pc_pct[day]),
                                  float(rv_pct[day]), "TAIFEX" if has_macro else "TAIEX_RV20", regime, count)
    return states
