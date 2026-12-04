"""Optional official fallback for unavailable per-issuer FinMind fundamentals."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from hashlib import sha256
import json
from math import nan
import re

import requests

from data_collector.monthly_revenue import FIRST_MONTH, shift_month
from data_collector.v3_macro_etf import TableRows
from data_collector.v32_financials import FINANCIAL_END, Filing, quarter_number, shift_quarter
from twquant.sources import Client, SourceError, atomic, write_json


MOPS = "https://mopsov.twse.com.tw"
INCOME = MOPS + "/mops/web/ajax_t163sb04"
MONTHLY = MOPS + "/nas/t21/{venue}/t21sc03_{year}_{month}_0.html"
MARKETS = ("sii", "otc")
INCOME_FIELDS = {"營業收入": "revenue", "營業毛利（毛損）": "gross_profit",
                 "營業利益（損失）": "operating_income", "基本每股盈餘（元）": "eps"}


def decode(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError:
        return raw.decode("cp950")


def number(value):
    raw = str(value).strip().replace(",", "")
    if raw in {"", "-", "--", "N/A"}:
        return nan
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1]
    return float(raw)


def aggregate_income(raw, period=None, venue=None):
    """MOPS aggregate columns are fiscal year-to-date, unlike its issuer-specific tables."""
    fields = {}
    rows = {}
    html = decode(raw)
    if period is not None:
        market = "上市" if venue == "sii" else "上櫃"
        heading = f"{market}公司第{'一二三四'[quarter_number(period)-1]}季資料"
        if heading not in html[:4000] or "累計金額" not in html[:4000]:
            raise ValueError("MOPS response heading did not confirm the requested quarter and venue")
    for row in TableRows(html).rows:
        if row[0] == "公司代號":
            fields = {INCOME_FIELDS[head]: i for i, head in enumerate(row) if head in INCOME_FIELDS}
            continue
        if len(row[0]) != 4 or not row[0].isascii() or not row[0].isdigit() or not fields:
            continue
        values = {k: number(row[i]) * (1 if k == "eps" else 1000) for k, i in fields.items() if i < len(row)}
        if row[0] in rows:
            raise ValueError(f"Duplicate company in MOPS cumulative report: {row[0]}")
        rows[row[0]] = values
    if not rows:
        raise ValueError("MOPS cumulative income table has no company rows")
    return rows


def aggregate_month(raw, period=None, venue=None):
    """MOPS displays revenues in NT$ thousands. Reuse the issuer-month schema in the report."""
    rows = {}
    current_column = None
    html = decode(raw)
    if period is not None:
        market = "上市" if venue == "sii" else "上櫃"
        heading = rf"{market}公司\s*{period.year-1911}\s*年\s*0?{period.month}\s*月"
        if not re.search(heading, html[:6000]):
            raise ValueError("MOPS response heading did not confirm the requested month and venue")
    for row in TableRows(html).rows:
        if "當月營收" in row:
            current_column = row.index("當月營收")
            continue
        if (current_column is None or len(row) <= current_column or len(row[0]) != 4
                or not row[0].isascii() or not row[0].isdigit()):
            continue
        value = number(row[current_column])
        if value == value:
            if row[0] in rows and rows[row[0]] != int(value) * 1000:
                raise ValueError(f"Conflicting MOPS month rows for {row[0]}")
            rows[row[0]] = int(value) * 1000
    if not rows:
        raise ValueError("MOPS monthly revenue table has no issuer rows")
    return rows


def archive_jobs(*, income=True, revenue=True):
    if income:
        period = date(2013, 12, 31)
        while period <= FINANCIAL_END:
            for venue in MARKETS:
                yield ("income", period, venue, INCOME,
                       dict(encodeURIComponent="1", step="1", firstin="1", off="1", TYPEK=venue,
                            year=str(period.year - 1911), season=f"{quarter_number(period):02}"))
            period = shift_quarter(period, 1)
    if revenue:
        month = FIRST_MONTH
        while month <= date(2026, 10, 1):
            for venue in MARKETS:
                yield "revenue", month, venue, MONTHLY.format(venue=venue, year=month.year-1911, month=month.month), None
            month = shift_month(month, 1)


def collect_archive(root, cfg, *, income=True, revenue=True):
    client = Client(root / "raw", cfg)
    target = root / "mops_archive"
    jobs = list(archive_jobs(income=income, revenue=revenue))

    def fetch(job):
        kind, period, venue, url, form = job
        path = target / kind / f"{venue}-{period}.html"
        if path.is_file():
            return path.name, None
        try:
            client.reserve(url)
            result = requests.request("POST" if form else "GET", url, data=form, timeout=13)
            result.raise_for_status()
            (aggregate_income if kind == "income" else aggregate_month)(result.content, period, venue)
            atomic(path, result.content)
            return path.name, None
        except (SourceError, requests.RequestException, ValueError, UnicodeError) as error:
            return path.name, type(error).__name__ + ": " + str(error)

    errors = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, (name, error) in enumerate(pool.map(fetch, jobs), 1):
            if error:
                errors[name] = error
            if i % 25 == 0:
                print(f"MOPS archives {i}/{len(jobs)}, unavailable {len(errors)}", flush=True)
    write_json(target / ("errors_income.json" if income and not revenue else
                         "errors_revenue.json" if revenue and not income else "errors.json"), errors)
    return errors


def read_archive(root, symbols):
    finance, revenue = defaultdict(dict), defaultdict(dict)
    source, errors = {}, {}
    scope = set(symbols)
    for kind, period, venue, _, _ in archive_jobs():
        path = root / "mops_archive" / kind / f"{venue}-{period}.html"
        if not path.is_file():
            continue
        payload = path.read_bytes()
        try:
            rows = (aggregate_income if kind == "income" else aggregate_month)(payload, period, venue)
        except (ValueError, UnicodeError) as error:
            errors[f"{kind}/{path.name}"] = str(error)
            continue
        source[f"{kind}/{path.name}"] = sha256(payload).hexdigest()
        for symbol in scope & rows.keys():
            value = rows[symbol]
            destination = finance if kind == "income" else revenue
            if period in destination[symbol]:
                old = destination[symbol][period]
                if (kind == "income" and json.dumps(old, sort_keys=True) != json.dumps(value, sort_keys=True)
                        or kind == "revenue" and old != value):
                    # Transfers can generate duplicate issuer reports. Never choose by today's venue.
                    errors[f"{kind}/{symbol}/{period}"] = "TWSE and TPEx report conflicting values"
                    destination[symbol][period] = None
                continue
            destination[symbol][period] = value
    return ({s: tuple(Filing(day, basis="cumulative", **value) for day, value in sorted(rows.items())
                      if value is not None) for s, rows in finance.items()},
            {s: {day: value for day, value in rows.items() if value is not None} for s, rows in revenue.items()},
            source, errors)
