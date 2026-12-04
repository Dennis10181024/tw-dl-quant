"""Point-in-time formation rosters, listing intervals, and liquidity eligibility."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
import csv
import re
from urllib.parse import urlparse

import yaml

from .config import HOLDOUT
from .market import dec

EXCHANGES = {
    "TWSE": "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
    "TPEx": "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes",
}
DELISTINGS = {
    "TWSE": "https://www.twse.com.tw/rwd/zh/company/suspendListing",
    "TPEx": "https://www.tpex.org.tw/www/zh-tw/company/deListed",
}


def load_universe(path: Path):
    config = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if config["lot_mode"] not in {"whole_lot", "odd_lot"}:
        raise ValueError("Unsupported execution lot type")
    select = config["selection"]
    if not date(2015, 1, 1) <= select["formation_session"] <= select["comparison_session"] < HOLDOUT:
        raise ValueError("Universe roster dates must be in the development period")
    return config


def exchange_quotes(client, market, session, *, authorized_end=None):
    if session >= HOLDOUT and (authorized_end is None or session > authorized_end):
        raise ValueError("Holdout exchange requests are sealed")
    if market == "TWSE":
        params = dict(date=session.strftime("%Y%m%d"), type="ALLBUT0999", response="json")
    else:
        params = dict(date=session.strftime("%Y/%m/%d"), response="json")

    def parse(body):
        from .sources import SourceError
        if body.get("date", "").replace("/", "").replace("-", "") != session.strftime("%Y%m%d"):
            raise SourceError(f"{market}: daily quotes response does not match {session}")
        fields = "證券代號" if market == "TWSE" else "代號"
        for table in body.get("tables", []):
            if fields in (table.get("fields") or []):
                return table["data"]
        raise SourceError(f"{market}: ordinary quotes table unavailable for {session}")

    rows = client.fetch(EXCHANGES[market], params, parse)
    result = {}
    for row in rows:
        symbol = str(row[0]).strip()
        if not (len(symbol) == 4 and symbol.isascii() and symbol.isdigit() and not symbol.startswith("00")):
            continue
        positions = (2, 4, 5, 6, 7, 8) if market == "TWSE" else (8, 9, 4, 5, 6, 2)
        fields = [str(row[i]).replace(",", "").strip() for i in positions]
        if any(value in {"", "--", "---", "-", "----", "N/A"} for value in fields):
            continue
        try:
            numbers = [dec(v) for v in fields]
        except ArithmeticError:
            continue
        if min(numbers) <= 0:
            continue
        roc_day = f"{session.year - 1911}/{session:%m/%d}"
        result[symbol] = [roc_day, *fields]
    return result


def formation_roster(quotes, options, pool_name):
    select = options["selection"]
    spec = select["pools"][pool_name]
    roster = {}
    for market, key in (("TWSE", "twse"), ("TPEx", "tpex")):
        ranked = sorted(
            (symbol for symbol, row in quotes[market].items() if dec(row[6]) >= dec(select["min_price"])),
            key=lambda symbol: (-dec(quotes[market][symbol][2]), symbol),
        )
        additions = []
        if market == "TWSE":
            additions.extend([s for s in ranked if s.startswith("1")][:spec["traditional"]])
            additions.extend([s for s in ranked if s.startswith("28")][:spec["financial"]])
        chosen = list(dict.fromkeys([*additions, *ranked]))[:spec[key]]
        roster.update({symbol: market for symbol in chosen})
    return roster


def load_lifecycle(path: Path, start: date, end: date):
    """Load a bounded, source-attributed TWSE/TPEx listing and termination extract."""
    records = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            market, symbol = row["market"], row["symbol"]
            event = row["event"]
            effective = date.fromisoformat(row["effective"])
            if effective >= HOLDOUT or (row["announced_at"]
                and datetime.fromisoformat(row["announced_at"]).date() >= HOLDOUT):
                raise ValueError("Lifecycle extract contains a sealed date")
            if (market not in EXCHANGES or event not in {"listing", "delisting", "merger", "transfer"}
                    or urlparse(row["source"]).scheme != "https"
                    or urlparse(row["source"]).hostname != urlparse(EXCHANGES[market]).hostname):
                raise ValueError("Lifecycle row requires a supported event and official exchange source")
            if event != "listing" and not start <= effective <= end:
                continue
            announced = (datetime.fromisoformat(row["announced_at"]) if row["announced_at"]
                         else datetime.combine(effective, time(0)))
            if announced.date() > effective:
                raise ValueError("Lifecycle announcement is later than its effective date")
            key = market, symbol, event, effective
            if key in records:
                raise ValueError(f"Duplicate lifecycle event {key}")
            records[key] = dict(market=market, symbol=symbol, event=event, effective=effective,
                                announced_at=announced, source=row["source"],
                                continuity=(row.get("continuity") or "").strip())
    return list(records.values())


def delistings(client, start, end, *, authorized_end=None):
    from .sources import SourceError
    if not (start <= end and (end < HOLDOUT or authorized_end is not None and end <= authorized_end)):
        raise ValueError("Termination requests must remain before the holdout")
    for market, endpoint in DELISTINGS.items():
        for year in range(start.year, end.year + 1):
            offset, total = 0, None
            seen = set()
            while total is None or offset < total:
                params = (dict(date=f"{year}0101", response="json") if market == "TWSE" else
                          {"date": str(year), "code": "", "reason": "", "response": "json",
                           "paging-offset": offset, "paging-size": 100})

                def parse(body):
                    nonlocal total
                    if str(body.get("stat", body.get("status"))).upper() != "OK":
                        raise SourceError(f"{market} termination history could not verify year {year}")
                    table = body if market == "TWSE" else body["tables"][0]
                    rows = table["data"]
                    total = int(table.get("totalCount", len(rows)))
                    date_index = 0 if market == "TWSE" else 2
                    if any(int(re.split("[/-]", row[date_index])[0]) != year - 1911 for row in rows):
                        raise SourceError(f"{market} termination history returned dates outside {year}")
                    return rows

                rows = client.fetch(endpoint, params, parse)
                for row in rows:
                    day, _, symbol = row[:3] if market == "TWSE" else (row[2], row[1], row[0])
                    reason = "" if market == "TWSE" else row[3]
                    year_roc, month, number = map(int, re.split("[/-]", day))
                    effective = date(year_roc + 1911, month, number)
                    key = str(symbol), effective
                    if key in seen:
                        raise SourceError(f"{market} returned repeated termination rows across pages")
                    seen.add(key)
                    if not start <= effective <= end or not (len(symbol) == 4 and symbol.isdecimal()):
                        continue
                    transfer = market == "TPEx" and any(word in reason for word in ("轉上市", "改列上市", "轉為上市"))
                    event = "transfer" if transfer else "merger" if "合併" in reason else "delisting"
                    yield dict(market=market, symbol=symbol, event=event, effective=str(effective),
                               announced_at="", source=endpoint, continuity="same_security" if transfer else "")
                if not rows and offset < total:
                    raise SourceError(f"{market} termination history pagination is incomplete for {year}")
                offset += len(rows)


def roster_memberships(roster, formation, lifecycle):
    intervals = []
    for symbol, market in roster.items():
        listing = [r for r in lifecycle if r["symbol"] == symbol and r["market"] == market
                   and r["event"] == "listing"]
        start = max(formation, min((row["effective"] for row in listing), default=formation))
        endings = [r for r in lifecycle if r["symbol"] == symbol
                   and r["event"] in {"delisting", "merger", "transfer"} and r["effective"] > start]
        current_market, termination = market, None
        for row in sorted(endings, key=lambda record: record["effective"]):
            if row["market"] != current_market:
                continue
            if row["event"] == "transfer" and row["continuity"] == "same_security":
                current_market = "TWSE" if current_market == "TPEx" else "TPEx"
            else:
                termination = row
                break
        first = dict(symbol=symbol, first_session=str(start),
                     known_at=datetime.combine(start, time(20)).isoformat(),
                     source=EXCHANGES[market])
        if termination:
            first.update(last_session=str(termination["effective"] - timedelta(days=1)),
                         exit_announced_at=termination["announced_at"].isoformat(),
                         source=termination["source"])
        intervals.append(first)
    return intervals


def venue_on(roster, lifecycle, symbol, day):
    market = roster.get(symbol)
    for row in sorted((r for r in lifecycle if r["symbol"] == symbol and r["event"] == "transfer"
                       and r["continuity"] == "same_security" and r["effective"] <= day),
                      key=lambda record: record["effective"]):
        if row["market"] == market:
            market = "TWSE" if market == "TPEx" else "TPEx"
    return market
