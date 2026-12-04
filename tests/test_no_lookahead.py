from dataclasses import replace
from datetime import datetime, time

import pytest

from twquant.engine import Signal
from twquant.market import dec, price_on_tick
from twquant.strategy import build_features, trend_pullback
from twquant.synthetic import example


def test_all_future_ohlcv_institutional_and_index_perturbations_leave_exact_zero(cfg):
    whole = example(cfg)
    t = whole.calendar[105]
    scope = dict(min_price=15, min_turnover_20=100_000_000, max_active=1)
    original = build_features(cfg, whole)
    original_signals = trend_pullback(cfg, whole, original, scope)
    assert any(day <= t for day in original_signals)
    changed_bars = {}
    for key, bar in whole.bars.items():
        if key[0] <= t:
            changed_bars[key] = bar
            continue
        o, h, low, c = (price_on_tick(x * 2) for x in (bar.open, bar.high, bar.low, bar.close))
        changed_bars[key] = replace(bar, open=o, high=h, low=low, close=c, limit_exempt=True,
                                    volume=bar.volume + 25, turnover=bar.turnover * 99)
    changed_flows = {key: replace(row, foreign=-row.foreign, trust=-row.trust, dealer=-row.dealer)
                     if key[0] > t else row for key, row in whole.flows.items()}
    changed_index = {day: (value * 10, published) if day > t else (value, published)
                     for day, (value, published) in whole.index.items()}
    changed = replace(whole, bars=changed_bars, flows=changed_flows, index=changed_index)
    perturbed = build_features(cfg, changed)
    keys = {key for key in original if key[0] <= t}
    assert keys == {key for key in perturbed if key[0] <= t}
    assert max(abs(value - perturbed[key].values[name]) for key in keys
               for name, value in original[key].values.items()) == 0.0
    assert all(original[key] == perturbed[key] for key in keys)
    new_signals = trend_pullback(cfg, changed, perturbed, scope)
    assert {day: rows for day, rows in original_signals.items() if day <= t} == {
        day: rows for day, rows in new_signals.items() if day <= t
    }
    with pytest.raises(ValueError, match="Invalid signal"):
        Signal("2330", datetime.combine(t, time(21, 31)), dec(1), dec(100), "late")
