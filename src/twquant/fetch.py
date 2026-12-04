"""Resumable FinMind ingestion. Stored snapshots are indexed per experiment."""

from datetime import date
import logging
from pathlib import Path

from .sources import Client, QuotaExceeded, SourceError
from .universe import EXCHANGES, exchange_quotes, formation_roster, roster_memberships, venue_on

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


def collect(cfg, root: Path, symbols, start, end, *, refresh=False, offline=False, official_limits=False,
            universe=None, pool=None, lifecycle=()):
    cfg.check(start, end)
    client = Client(root / "raw", cfg, refresh=refresh, offline=offline)
    tables = {}
    errors = {}
    quota_message = None
    roster = {}
    formation = {}
    if pool:
        formation_day = universe["selection"]["formation_session"]
        comparison_day = universe["selection"]["comparison_session"]
        if formation_day > end:
            raise ValueError("The experiment ends before the historical roster was observable")
        for market in EXCHANGES:
            formation[market] = exchange_quotes(client, market, formation_day)
        roster = formation_roster(formation, universe, pool)
        for record in lifecycle:
            if (record["event"] == "listing" and formation_day < record["effective"] <= end):
                roster.setdefault(record["symbol"], record["market"])
        symbols = tuple(roster)
    if not symbols:
        raise ValueError("The planned stock universe is empty")

    def add(name, dataset, symbol, first, last):
        nonlocal quota_message
        client.offline = offline or quota_message is not None
        try:
            rows = client.finmind(dataset, symbol, first, last)
        except QuotaExceeded as error:
            quota_message = str(error)
            errors.setdefault(name, []).append(f"{symbol or 'market'}: {error}")
            LOG.warning("%s", error)
        except SourceError as error:
            errors.setdefault(name, []).append(f"{symbol or 'market'}: {error}")
            if not quota_message:
                LOG.warning("%s", error)
        else:
            tables.setdefault(name, []).extend(rows)

    # The dividend announcement table uses an issuer record date, potentially
    # much earlier than cash/stock ex dates. Pull it from the development start.
    for name, dataset in STOCK_TABLES.items():
        if name == "limits" and not official_limits:
            continue
        if name == "capital_reductions" and pool:
            # Wide historical price anomalies trigger explicit event review.
            # The per-symbol census is available by running the targeted downloader.
            continue
        for symbol in symbols:
            if name in {"prices", "flows", "limits"} and not pool:
                for year in range(start.year, end.year + 1):
                    first = max(start, date(year, 1, 1))
                    last = min(end, date(year, 12, 31))
                    add(name, dataset, symbol, first, last)
            else:
                add(name, dataset, symbol, cfg.periods.start if name == "dividends" else start, end)
    for name, (dataset, symbol) in MARKET_TABLES.items():
        add(name, dataset, symbol, start, end)
    crosscheck = {}
    client.offline = offline
    if pool:
        later = {}
        for market in EXCHANGES:
            if start <= comparison_day <= end:
                try:
                    later[market] = exchange_quotes(client, market, comparison_day)
                except SourceError as error:
                    LOG.warning("%s late crosscheck unavailable; retaining formation-day evidence: %s", market, error)
        for symbol in symbols:
            initial_market = roster[symbol]
            final_market = venue_on(roster, lifecycle, symbol, comparison_day)
            periods = formation[initial_market], later.get(final_market, {})
            crosscheck[symbol] = [q[symbol] for q in periods if symbol in q]
    else:
        for symbol in symbols:
            try:
                crosscheck[symbol] = client.twse(symbol, end.replace(day=1))
            except SourceError as error:
                errors.setdefault("crosscheck", []).append(f"{symbol}: {error}")
    manifest = dict(errors=errors, sources=client.used, start=str(start), end=str(end), symbols=list(symbols))
    if quota_message:
        manifest["quota"] = quota_message
    if pool:
        selection = universe["selection"]
        manifest["universe"] = dict(
            pool=pool, roster=roster, formation_session=str(formation_day),
            min_price=selection["min_price"], min_turnover_20=selection["min_turnover_20"],
            max_active=selection["pools"][pool]["max_active"],
            lifecycle_records=len(lifecycle),
        )
        existing = {row["symbol"]: row for row in roster_memberships(roster, formation_day, lifecycle)}
        manifest["memberships"] = list(existing.values())
    return tables, crosscheck, manifest
