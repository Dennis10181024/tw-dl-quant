"""Resumable FinMind ingestion. Stored snapshots are indexed per experiment."""

from datetime import date
import logging
from pathlib import Path

from .sources import Client, SourceError

STOCK_TABLES = {
    "prices": "TaiwanStockPrice",
    "flows": "TaiwanStockInstitutionalInvestorsBuySell",
    "limits": "TaiwanStockPriceLimit",
    "dividend_results": "TaiwanStockDividendResult",
    "dividends": "TaiwanStockDividend",
    "capital_reductions": "TaiwanStockCapitalReductionReferencePrice",
}
MARKET_TABLES = {
    "calendar": ("TaiwanStockTradingDate", None),
    "index": ("TaiwanStockPrice", "TAIEX"),
    "benchmark": ("TaiwanStockTotalReturnIndex", "TAIEX"),
}
LOG = logging.getLogger(__name__)


def collect(cfg, root: Path, symbols, start, end, *, refresh=False, offline=False, official_limits=False):
    cfg.check(start, end)
    client = Client(root / "raw", cfg, refresh=refresh, offline=offline)
    tables = {}
    errors = {}

    def add(name, dataset, symbol, first, last):
        try:
            rows = client.finmind(dataset, symbol, first, last)
        except SourceError as error:
            errors.setdefault(name, []).append(str(error))
            LOG.warning("%s", error)
        else:
            tables.setdefault(name, []).extend(rows)

    # The dividend announcement table uses an issuer record date, potentially
    # much earlier than cash/stock ex dates. Pull it from the development start.
    for name, dataset in STOCK_TABLES.items():
        if name == "limits" and not official_limits:
            continue
        for symbol in symbols:
            if name in {"prices", "flows", "limits"}:
                for year in range(start.year, end.year + 1):
                    first = max(start, date(year, 1, 1))
                    last = min(end, date(year, 12, 31))
                    add(name, dataset, symbol, first, last)
            else:
                add(name, dataset, symbol, cfg.periods.start if name == "dividends" else start, end)
    for name, (dataset, symbol) in MARKET_TABLES.items():
        add(name, dataset, symbol, start, end)
    crosscheck = {}
    for symbol in symbols:
        try:
            crosscheck[symbol] = client.twse(symbol, end.replace(day=1))
        except SourceError as error:
            errors.setdefault("crosscheck", []).append(f"{symbol}: {error}")
    manifest = dict(errors=errors, sources=client.used, start=str(start), end=str(end), symbols=list(symbols))
    return tables, crosscheck, manifest
