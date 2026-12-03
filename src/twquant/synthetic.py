"""Deterministic example data with no market observations."""

from datetime import date, datetime, timedelta
from math import sin

from .market import Bar, Flow, Market, dec, price_on_tick


def example(cfg):
    cursor = date(2019, 1, 2)
    days = []
    while len(days) < 145:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    symbols = ("SYN_A", "SYN_B")
    bars, flows, index, benchmark = {}, {}, {}, {}
    for i, day in enumerate(days):
        close = dec(10_000 + 7 * i)
        index[day] = close, datetime.combine(day, cfg.data.index_ready)
        benchmark[day] = close * dec("1.001")
    for j, symbol in enumerate(symbols):
        prior = dec(45 + j * 20)
        for i, day in enumerate(days):
            close = price_on_tick(dec(45 + j * 20 + 0.1 * i + 1.5 * sin((i + j * 4) / 4)))
            opening = price_on_tick((close + prior) / 2)
            highest = price_on_tick(max(opening, close) + dec("0.8"))
            lowest = price_on_tick(min(opening, close) - dec("0.8"))
            bars[day, symbol] = Bar(opening, highest, lowest, close, 5_000_000,
                                    dec(450_000_000), prior, available_at=datetime.combine(
                                        day, cfg.data.price_ready))
            flows[day, symbol] = Flow(14_000, 1400, -1500,
                                     datetime.combine(day, cfg.data.institutional_ready))
            prior = close
    return Market(tuple(days), symbols, bars, flows, index, benchmark)
