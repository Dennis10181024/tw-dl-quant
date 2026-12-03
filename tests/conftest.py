from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from twquant.config import load_config
from twquant.engine import Signal
from twquant.market import Bar, Market, dec


@pytest.fixture
def cfg():
    return load_config(Path("configs/phase1.toml"))


@pytest.fixture
def days():
    return tuple(date(2023, 5, 8) + timedelta(days=i) for i in range(5))


def bar(day, o=100, h=101, l=99, c=100, reference=100, *, exempt=False):
    return Bar(*(dec(x) for x in (o, h, l, c)), 1_000_000, dec(300_000_000),
               dec(reference), exempt, datetime.combine(day, time(17, 30)))


def signal(day, symbol="AA", atr=4):
    return Signal(symbol, datetime.combine(day, time(21)), dec(atr), dec(300_000_000), "test")


def market(days, movements=None, *, symbols=("AA",), **kwargs):
    movements = movements or {}
    bars = {}
    for day in days:
        for symbol in symbols:
            key = day, symbol
            params = movements.get(key, ())
            if params is not None:
                bars[key] = bar(day, *params)
    return Market(days, symbols, bars, **kwargs)
