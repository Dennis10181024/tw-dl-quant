"""Exchange price ladder and the input contract shared by all simulations."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP

ZERO = Decimal("0")
CENT = Decimal("0.01")
TICKS = (
    (10, Decimal("0.01")), (50, Decimal("0.05")), (100, Decimal("0.10")),
    (500, Decimal("0.50")), (1000, Decimal("1")), (Decimal("Infinity"), Decimal("5")),
)
LIMIT_CHANGE = date(2015, 6, 1)


def dec(value) -> Decimal:
    return Decimal(str(value))


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def tick(price: Decimal) -> Decimal:
    return next(step for bound, step in TICKS if price < bound)


def price_on_tick(price: Decimal, *, up: bool = False) -> Decimal:
    price = max(CENT, price)
    step = tick(price)
    rounding = ROUND_CEILING if up else ROUND_FLOOR
    return (price / step).to_integral_value(rounding=rounding) * step


def limits(day: date, reference: Decimal) -> tuple[Decimal, Decimal]:
    width = dec("0.07" if day < LIMIT_CHANGE else "0.10")
    lower = price_on_tick(reference * (1 - width), up=True)
    upper = price_on_tick(reference * (1 + width))
    base = price_on_tick(reference)
    if lower >= base:
        lower = price_on_tick(base - CENT)
    if upper <= base:
        upper = price_on_tick(base + CENT, up=True)
    return lower, upper


@dataclass(frozen=True)
class Bar:
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    turnover: Decimal
    reference: Decimal
    limit_exempt: bool = False
    available_at: datetime | None = None
    exchange_limits: tuple[Decimal, Decimal] | None = None

    def __post_init__(self):
        prices = (self.open, self.high, self.low, self.close, self.reference)
        if any(not p.is_finite() or p <= 0 for p in prices):
            raise ValueError("Invalid bar price")
        if (self.volume <= 0 or not self.turnover.is_finite() or self.turnover <= 0
                or not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high):
            raise ValueError("Invalid OHLCV")
        if any(p != price_on_tick(p) for p in prices[:4]):
            raise ValueError("Raw bar price is off the stock tick ladder")
        if self.exchange_limits and (self.limit_exempt or not
            ZERO < self.exchange_limits[0] <= self.reference <= self.exchange_limits[1]
        ):
            raise ValueError("Invalid exchange limits")

    def bounds(self, session: date) -> tuple[Decimal, Decimal]:
        if self.limit_exempt:
            return ZERO, Decimal("Infinity")
        if self.exchange_limits:
            return self.exchange_limits
        return limits(session, self.reference)


@dataclass(frozen=True)
class Flow:
    foreign: int
    trust: int
    dealer: int
    available_at: datetime


@dataclass(frozen=True)
class Action:
    session: date
    symbol: str
    announced_at: datetime
    reference: Decimal
    cash_per_old: Decimal = ZERO
    pay_date: date | None = None
    shares_per_old: Decimal = Decimal("1")
    delivery_date: date | None = None

    def __post_init__(self):
        if (self.announced_at.date() >= self.session or self.reference <= 0
                or self.cash_per_old < 0 or self.shares_per_old <= 0):
            raise ValueError("Invalid corporate action or knowledge time")
        if self.cash_per_old and (self.pay_date is None or self.pay_date < self.session):
            raise ValueError("Cash distribution needs a valid payment date")
        if self.shares_per_old != 1 and (
            self.delivery_date is None or self.delivery_date < self.session
        ):
            raise ValueError("Share change needs a valid delivery date")


@dataclass(frozen=True)
class Membership:
    symbol: str
    first_session: date
    last_session: date | None
    known_at: datetime
    exit_announced_at: datetime | None = None

    def __post_init__(self):
        if (self.last_session is None) != (self.exit_announced_at is None):
            raise ValueError("Closing a membership needs its announcement time")
        if self.last_session is not None and self.last_session < self.first_session:
            raise ValueError("Invalid membership interval")

    def eligible(self, as_of: datetime) -> bool:
        session = as_of.date()
        return (self.known_at <= as_of and self.first_session <= session
                and (self.exit_announced_at is None or self.exit_announced_at > as_of
                     or session <= self.last_session))


@dataclass
class Market:
    calendar: tuple[date, ...]
    symbols: tuple[str, ...]
    bars: dict[tuple[date, str], Bar]
    flows: dict[tuple[date, str], Flow] = field(default_factory=dict)
    index: dict[date, tuple[Decimal, datetime]] = field(default_factory=dict)
    benchmark: dict[date, Decimal] = field(default_factory=dict)
    actions: dict[tuple[date, str], Action] = field(default_factory=dict)
    status: dict[tuple[date, str], str] = field(default_factory=dict)
    memberships: tuple[Membership, ...] = ()

    def __post_init__(self):
        if not self.calendar or tuple(sorted(set(self.calendar))) != self.calendar:
            raise ValueError("Calendar must be nonempty, unique and sorted")
        days = set(self.calendar)
        symbols = set(self.symbols)
        for table in (self.bars, self.flows, self.actions, self.status):
            if any(day not in days or symbol not in symbols for day, symbol in table):
                raise ValueError("Data key outside calendar or universe")
        for (day, symbol), bar in self.bars.items():
            if self.status.get((day, symbol)) in {"halt", "delisted", "missing", "no_price"}:
                raise ValueError("Tradable bar conflicts with explicit status")
            lo, hi = bar.bounds(day)
            if bar.low < lo or bar.high > hi:
                raise ValueError(f"Bar outside exchange bounds: {day} {symbol}")
        for key, action in self.actions.items():
            if key != (action.session, action.symbol):
                raise ValueError("Invalid corporate action key")
            bar = self.bars.get(key)
            if bar is not None and bar.reference != action.reference:
                raise ValueError("Action reference disagrees with bar")

    def available(self, as_of: datetime, symbol: str) -> bool:
        if self.memberships:
            return any(row.symbol == symbol and row.eligible(as_of) for row in self.memberships)
        return symbol in self.symbols

    def state(self, day: date, symbol: str) -> str:
        key = day, symbol
        return self.status.get(key, "tradable" if key in self.bars else "missing")
