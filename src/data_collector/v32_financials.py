"""Point-in-time quarterly income statement normalization and feature alignment."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite, nan
from pathlib import Path

import numpy as np


FINMIND_DATASET = "TaiwanStockFinancialStatements"
FINANCIAL_START = date(2013, 12, 1)
FINANCIAL_END = date(2026, 9, 30)
FEATURES = ("gross_margin", "op_margin", "op_margin_yoy", "op_margin_qoq",
            "gross_margin_yoy", "eps_yoy", "op_income_growth_yoy")
FIELDS = {"Revenue": "revenue", "GrossProfit": "gross_profit", "OperatingIncome": "operating_income", "EPS": "eps"}
FINANCIAL_PREFIXES = ("28", "58", "60")
HOLDING_CODES = frozenset({str(n) for n in range(2880, 2893)} | {"5880"})
QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))
GROWTH_CLIP = 5.0
MOPS_INCOME = "https://mopsov.twse.com.tw/mops/web/ajax_t164sb04"
MOPS_SAMPLE = {"2330": "sii", "2317": "sii", "6147": "otc"}
MOPS_FIELDS = {"營業收入合計": "revenue", "營業毛利（毛損）": "gross_profit",
               "營業利益（損失）": "operating_income", "基本每股盈餘": "eps"}


def quarter_number(period):
    try:
        return QUARTER_ENDS.index((period.month, period.day)) + 1
    except ValueError as error:
        raise ValueError(f"Expected a calendar fiscal quarter end: {period}") from error


def shift_quarter(period, offset):
    year, quarter = divmod(period.year * 4 + quarter_number(period) - 1 + offset, 4)
    return date(year, *QUARTER_ENDS[quarter])


def filing_deadline(symbol, period):
    q = quarter_number(period)
    if q == 4:
        return date(period.year + 1, 3, 31)
    month, day = ((5, 15), (8, 14), (11, 14))[q - 1]
    if q == 2 and symbol.startswith(FINANCIAL_PREFIXES):
        day = 31
    return date(period.year, month, day)


def availability_index(calendar, symbol, period, released=None):
    deadline = filing_deadline(symbol, period)
    if released is None and symbol in HOLDING_CODES and quarter_number(period) in (1, 3):
        deadline = max(deadline, period + timedelta(days=60))
    statutory = bisect_right(calendar, deadline)
    return max(statutory, bisect_left(calendar, released)) if released else statutory


@dataclass(frozen=True)
class Filing:
    period: date
    revenue: float = nan
    gross_profit: float = nan
    operating_income: float = nan
    eps: float = nan
    released: date | None = None
    basis: str = "single"
    quarterly_eps: float = nan
    constant_share_basis: bool = False

    def __post_init__(self):
        quarter_number(self.period)
        if self.basis not in {"single", "cumulative"}:
            raise ValueError(f"Unsupported filing basis {self.basis}")
        if self.released is not None and self.released <= self.period:
            raise ValueError("Publication must follow the financial period")


def finmind_filings(rows, symbol):
    """FinMind's documented income-statement fields are already single-quarter."""
    observations = defaultdict(dict)
    for row in rows:
        field = FIELDS.get(row["type"])
        if field is None:
            continue
        if str(row["stock_id"]) != symbol:
            raise ValueError(f"Financial source has a different issuer for {symbol}")
        period = date.fromisoformat(row["date"][:10])
        quarter_number(period)
        releases = {date.fromisoformat(str(row[key])[:10])
                    for key in ("release_date", "publication_date", "announcement_date")
                    if row.get(key)}
        if len(releases) > 1:
            raise ValueError(f"Inconsistent publication dates for {symbol} {period}")
        if not FINANCIAL_START <= period <= FINANCIAL_END:
            raise ValueError(f"Financial observation outside requested quarters: {period}")
        values = observations[period, next(iter(releases), None)]
        raw_value = row["value"]
        value = float(raw_value) if raw_value not in (None, "", "--") else nan
        if field in values and not (values[field] == value or np.isnan(values[field]) and np.isnan(value)):
            raise ValueError(f"Unresolved filing revision {symbol} {period} {field}")
        values[field] = value if isfinite(value) else nan
    return tuple(Filing(period, released=released, **values) for (period, released), values in
                 sorted(observations.items(), key=lambda item: (item[0][0], item[0][1] or date.min)))


def single_quarter(item, previous=None):
    """Normalize an explicitly cumulative filing, with a guarded EPS conversion."""
    if item.basis == "single" or quarter_number(item.period) == 1:
        return np.array((item.revenue, item.gross_profit, item.operating_income,
                         item.quarterly_eps if isfinite(item.quarterly_eps) else item.eps))
    same_year_prefix = (previous is not None and previous.period == shift_quarter(item.period, -1)
                        and (previous.basis == "cumulative" or quarter_number(previous.period) == 1))
    if not same_year_prefix:
        return np.array((nan, nan, nan, item.quarterly_eps))
    eps = item.quarterly_eps
    if not isfinite(eps) and item.constant_share_basis and previous.constant_share_basis:
        eps = item.eps - previous.eps
    return np.array((item.revenue - previous.revenue, item.gross_profit - previous.gross_profit,
                     item.operating_income - previous.operating_income, eps))


def feature_row(period, known):
    def quarter(offset):
        key = shift_quarter(period, offset)
        item = known.get(key)
        return single_quarter(item, known.get(shift_quarter(key, -1))) if item else np.full(4, nan)

    def divide(value, denom):
        return value / denom if isfinite(value) and isfinite(denom) and denom > 0 else nan

    revenue, profit, operating, eps = quarter(0)
    annual_rev, annual_profit, annual_op, annual_eps = quarter(-4)
    prior_rev, _, prior_op, _ = quarter(-1)
    gross_margin = divide(profit, revenue)
    op_margin = divide(operating, revenue)
    eps_yoy = np.clip(divide(eps - annual_eps, max(abs(annual_eps), .5)), -GROWTH_CLIP, GROWTH_CLIP)
    op_yoy = np.clip(divide(operating - annual_op, abs(annual_op)), -GROWTH_CLIP, GROWTH_CLIP)
    return np.array((gross_margin, op_margin, op_margin - divide(annual_op, annual_rev),
                     op_margin - divide(prior_op, prior_rev), gross_margin - divide(annual_profit, annual_rev),
                     eps_yoy, op_yoy, float(not np.isfinite([revenue, profit, operating, eps]).all() or revenue <= 0)))


def financial_features(calendar, symbol, filings):
    """Sweep statutory and observed publication dates; future revisions leave the prefix unchanged."""
    shape = (len(calendar), len(FEATURES) + 1)
    result = np.full(shape, nan)
    result[:, -1] = 1
    if not calendar:
        return result
    changes, due = defaultdict(list), {}
    seen = set()
    for item in filings:
        key = item.period, item.released
        if key in seen:
            raise ValueError(f"Duplicate filing version for {symbol} {key}")
        seen.add(key)
        when = availability_index(calendar, symbol, item.period, item.released)
        if when < len(calendar):
            changes[when].append(item)
    period = date(2013, 12, 31)
    while period <= calendar[-1]:
        # The schedule marks the latest due period. Filing versions separately enforce their availability floor.
        when = bisect_right(calendar, filing_deadline(symbol, period))
        due[when] = period
        period = shift_quarter(period, 1)
    moments = sorted(i for i in set(changes) | set(due) if i < len(calendar))
    known, eligible_period = {}, None
    for i, end in zip(moments, [*moments[1:], len(calendar)]):
        eligible_period = due.get(i, eligible_period)
        for item in sorted(changes[i], key=lambda filing: filing.released or date.min):
            known[item.period] = item
        if eligible_period:
            result[i:end] = feature_row(eligible_period, known)
    return result


def parse_mops(raw, quarter):
    from data_collector.v3_macro_etf import TableRows

    rows = TableRows(raw.decode("utf-8")).rows
    direct, cumulative = {}, {}
    for row in rows:
        name = MOPS_FIELDS.get(row[0])
        if name is None or len(row) < 2 or not row[1]:
            continue
        multiply = 1 if name == "eps" else 1000
        current = float(row[1].replace(",", "")) * multiply
        direct[name] = current
        if quarter in (2, 3) and len(row) > 5 and row[5]:
            cumulative[name] = float(row[5].replace(",", "")) * multiply
    if set(direct) != set(FIELDS.values()) or quarter in (2, 3) and set(cumulative) != set(direct):
        raise ValueError("MOPS statement did not contain the expected period columns")
    return ({}, direct) if quarter == 4 else (direct, cumulative)


def mops_spot_checks(filings, cache: Path):
    checks = []
    for symbol in MOPS_SAMPLE:
        previous = {}
        issuer = {q.period: q for q in filings.get(symbol, ())}
        for quarter, (month, last) in enumerate(QUARTER_ENDS[1:], 2):
            path = cache / f"{symbol}-2024Q{quarter}.html"
            period = date(2024, month, last)
            if not path.is_file() or period not in issuer:
                checks.append(dict(symbol=symbol, period=str(period), result="unavailable"))
                continue
            direct, cumulative = parse_mops(path.read_bytes(), quarter)
            if quarter == 4 and previous:
                direct = {name: value - previous[name] for name, value in cumulative.items()}
            if not direct:
                checks.append(dict(symbol=symbol, period=str(period), result="unavailable"))
                continue
            row = issuer[period]
            actual = {name: getattr(row, name) for name in direct}
            matched = {name: abs(actual[name] - expected) < (.005 if name == "eps" else 1)
                       for name, expected in direct.items()}
            checks.append(dict(symbol=symbol, period=str(period), result="matched" if all(matched.values()) else
                               "mismatch", source=MOPS_INCOME, actual=actual, official=direct,
                               cumulative=cumulative, matches=matched,
                               method="direct MOPS quarter" if quarter != 4 else "MOPS annual less nine-month amount"))
            previous = cumulative
    return checks
