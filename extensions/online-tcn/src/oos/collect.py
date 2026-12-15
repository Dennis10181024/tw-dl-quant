"""Resumable, date-bounded Phase 3 source collection."""

from collections import defaultdict
from datetime import date
import json
from pathlib import Path

from twquant.sources import Client, FINMIND, QuotaExceeded, SourceError, write_json


START = date(2024, 1, 1)
FINAL = date(2026, 12, 3)
DECLARATION_START = date(2023, 1, 1)
REVENUE_START = date(2024, 1, 1)  # First indexed observation is revenue month 2023-12.
DATASETS = {
    "prices": "TaiwanStockPrice",
    "flows": "TaiwanStockInstitutionalInvestorsBuySell",
    "dividends": "TaiwanStockDividend",
    "dividend_results": "TaiwanStockDividendResult",
    "capital_reductions": "TaiwanStockCapitalReductionReferencePrice",
    "revenue": "TaiwanStockMonthRevenue",
}
MARKET = {
    "calendar": ("TaiwanStockTradingDate", None),
    "index": ("TaiwanStockPrice", "TAIEX"),
    "benchmark": ("TaiwanStockTotalReturnIndex", "TAIEX"),
}
PROTOCOL = Path("artifacts/oos/preregistered_protocol.md")


def pull(client, dataset, symbol, first, end, latest):
    if not DECLARATION_START <= first <= end <= latest:
        raise ValueError("Phase 3 request is outside the authorized window")
    params = dict(dataset=dataset, start_date=str(first), end_date=str(end))
    if symbol:
        params["data_id"] = symbol

    def parse(body):
        if str(body.get("status")) == "402":
            raise QuotaExceeded(f"FinMind quota for {dataset}")
        rows = body.get("data")
        if str(body.get("status")) != "200" or not isinstance(rows, list):
            raise SourceError(f"{dataset}: application status {body.get('status', 'missing')}")
        # TradingDate can return the full announced calendar. Filter to the
        # authorized dates before the authoritative local calendar is built.
        if dataset == MARKET["calendar"][0]:
            return [r for r in rows if first <= date.fromisoformat(r["date"][:10]) <= end]
        if any(not first <= date.fromisoformat(r["date"][:10]) <= end for r in rows):
            if dataset != DATASETS["dividends"]:
                raise SourceError(f"{dataset}: response dates outside requested window")
            # This endpoint filters using a different issuer date. Trim the
            # rows before use and keep only announcements already public.
            rows = [r for r in rows if first <= date.fromisoformat(r["date"][:10]) <= end]
        if symbol and symbol != "TAIEX" and any(str(r["stock_id"]) != symbol for r in rows):
            raise SourceError(f"{dataset}: response issuer differs for {symbol}")
        return rows

    return client.fetch(FINMIND, params, parse)


def collect(cfg, symbols, raw, *, end=FINAL, offline=False, forward=False):
    if not PROTOCOL.is_file() or end < START or (not forward and end > FINAL):
        raise ValueError("Phase 3 requires the fixed protocol and data cutoff")
    client = Client(raw, cfg, offline=offline)
    tables, errors = defaultdict(list), {}

    def fetch(name, dataset, symbol, start):
        try:
            tables[name].extend(pull(client, dataset, symbol, start, end, end))
        except QuotaExceeded as error:
            errors[f"{name}/{symbol}"] = str(error)
            client.offline = True
        except (SourceError, ValueError, KeyError) as error:
            errors[f"{name}/{symbol}"] = str(error)

    for name, (dataset, symbol) in MARKET.items():
        fetch(name, dataset, symbol, START)
    for name, dataset in DATASETS.items():
        start = DECLARATION_START if name == "dividends" else REVENUE_START if name == "revenue" else START
        for symbol in symbols:
            fetch(name, dataset, symbol, start)
        print(f"{name}: {len(tables[name]):,} rows ({len(errors)} requests unavailable so far)", flush=True)
    return tables, errors, client.used


def save_download(folder, tables, errors, sources, symbols, end):
    artifact = folder / "download.json"
    write_json(artifact, dict(tables=dict(tables), errors=errors, sources=sources, symbols=list(symbols),
                              start=str(START), end=str(end)))
    return artifact


def load_download(folder):
    result = json.loads((folder / "download.json").read_bytes())
    return result
