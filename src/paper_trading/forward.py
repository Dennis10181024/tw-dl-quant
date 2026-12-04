"""Read today's completed public observations without reopening the OOS run."""

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import json
from urllib.parse import urlencode

from oos.collect import DATASETS, MARKET, load_download, pull, save_download
from oos.data import verify
from scripts.collect_exchange_references import ENDPOINTS, extract
from twquant.sources import Client, write_json
from twquant.universe import EXCHANGES, exchange_quotes


TAIPEI = timezone(timedelta(hours=8))
FROZEN_DATA = Path("data/oos")
FORWARD = Path("data/paper_sources")


def completed_limit(now=None):
    now = datetime.now(TAIPEI) if now is None else now.astimezone(TAIPEI)
    return now.date() if now.time() >= time(21, 30) else now.date() - timedelta(days=1)


def latest_completed(cfg, cutoff=None):
    cutoff = cutoff or completed_limit()
    client = Client(FORWARD / "raw", cfg, refresh=True)
    first = cutoff - timedelta(days=10)
    quote = pull(client, *MARKET["index"], first, cutoff, cutoff)
    benchmark = pull(client, *MARKET["benchmark"], first, cutoff, cutoff)
    proven = {r["date"] for r in quote} & {r["date"] for r in benchmark}
    if not proven:
        raise ValueError("FinMind has no completed TAIEX and total-return observation in the probe window")
    return date.fromisoformat(max(proven))


def published_next(cfg, day):
    first, end = day + timedelta(days=1), day + timedelta(days=10)
    client = Client(FORWARD / "raw", cfg)
    planned = pull(client, *MARKET["calendar"], first, end, end)
    return min((date.fromisoformat(r["date"]) for r in planned), default=None)


def merge_unique(original, extension):
    return list({json.dumps(row, sort_keys=True): row for row in (*original, *extension)}.values())


def new_references(client, first, end, active):
    for venue, endpoint in ENDPOINTS.items():
        for year in range(first.year, end.year + 1):
            start, stop = max(first, date(year, 1, 1)), min(end, date(year, 12, 31))
            fmt = "%Y%m%d" if venue == "TWSE" else "%Y/%m/%d"
            params = dict(startDate=start.strftime(fmt), endDate=stop.strftime(fmt), response="json")
            if venue == "TPEx":
                params["code"] = ""
            source = endpoint + "?" + urlencode(params)
            body = client.fetch(endpoint, params, lambda raw: raw)
            if str(body.get("stat")).upper() != "OK":
                # Both venues report "no data" on dates with no corporate event.
                no_event = str(body.get("stat", ""))
                if no_event.startswith("很抱歉，沒有符合條件的資料") or no_event.startswith("查無資料"):
                    continue
                raise ValueError(f"Unable to verify latest {venue} corporate action references")
            yield from (r for r in extract(body, venue, year, source) if r["stock_id"] in active
                        and start <= date.fromisoformat(r["date"]) <= stop)


def refresh_forward(cfg, end, development, manifest):
    base = load_download(FROZEN_DATA)
    base_end = date.fromisoformat(base["end"])
    if end <= base_end:
        return verify(cfg, development, manifest, FROZEN_DATA, quality_path=FORWARD / "quality.md")
    client = Client(FORWARD / "raw", cfg)
    first = base_end + timedelta(days=1)
    tables = base["tables"].copy()
    errors = base["errors"].copy()

    def get(name, dataset, symbol, since):
        values = pull(client, dataset, symbol, since, end, end)
        tables[name] = merge_unique(tables.get(name, []), values)

    if (FORWARD / "download.json").is_file():
        prior = load_download(FORWARD)
        prior_day = date.fromisoformat(prior["end"])
        if base_end < prior_day <= end and not prior["errors"]:
            first = prior_day + timedelta(days=1)
            tables = prior["tables"].copy()
            base["sources"] = prior["sources"]
    official = json.loads((FROZEN_DATA / "exchange.json").read_bytes())
    if (FORWARD / "exchange.json").is_file():
        current = json.loads((FORWARD / "exchange.json").read_bytes())
        if date.fromisoformat(current["end"]) < first:
            official = current
    base_review = FROZEN_DATA / "reviewed.json"
    reviewed = json.loads(base_review.read_bytes()) if base_review.is_file() else {}
    paper_review = FORWARD / "reviewed.json"
    if paper_review.is_file():
        extras = json.loads(paper_review.read_bytes())
        reviewed = {name: merge_unique(reviewed.get(name, []), extras.get(name, []))
                    for name in reviewed.keys() | extras.keys()}
    if first <= end:
        active = [s for s in development.symbols if any(
            item.symbol == s and (item.last_session is None or item.last_session >= first)
            for item in development.memberships)]
        for name, (dataset, symbol) in MARKET.items():
            get(name, dataset, symbol, first)
        for symbol in active:
            for name in ("prices", "flows", "dividend_results", "capital_reductions"):
                get(name, DATASETS[name], symbol, first)
            if any(r["stock_id"] == symbol and r["date"] >= str(first) for r in tables.get("dividend_results", [])):
                get("dividends", DATASETS["dividends"], symbol, first - timedelta(days=180))
            get("revenue", DATASETS["revenue"], symbol, first.replace(day=1))
        for exchange in EXCHANGES:
            quote = exchange_quotes(client, exchange, end, authorized_end=end)
            for symbol in active:
                if symbol in quote:
                    rows = official["crosscheck"].get(symbol, [])
                    official["crosscheck"][symbol] = merge_unique(rows, [quote[symbol]])
        official["references"] = merge_unique(official["references"], list(new_references(client, first, end, active)))
        official["end"] = str(end)
        # The historical quality gate still rejects unexplained events.
        write_json(FORWARD / "exchange.json", official)
        write_json(paper_review, reviewed)
        save_download(FORWARD, tables, errors, base["sources"] + client.used, development.symbols, end)
    return verify(cfg, development, manifest, FORWARD, forward=True, quality_path=FORWARD / "quality.md")
