"""Gather date-bounded TWSE and TPEx evidence without modifying Phase 1.5 archives."""

import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlencode

from collect_exchange_references import ENDPOINTS, TWSE_DETAIL, extract
from ml_dataset.ranking_dataset import SNAPSHOT
from oos.collect import FINAL, START
from twquant.config import load_config
from twquant.data import read_snapshot
from twquant.market import dec
from twquant.sources import Client, write_json
from twquant.universe import DELISTINGS, EXCHANGES, delistings, exchange_quotes


SPOTS = (date(2024, 1, 2), date(2024, 8, 5), date(2025, 1, 2), date(2025, 7, 1),
         date(2026, 1, 5), date(2026, 7, 1), FINAL)


def details(client, row):
    session = date.fromisoformat(row["date"])
    if not START <= session <= FINAL:
        raise ValueError("Reference detail outside evaluation window")
    params = dict(STK_NO=row["stock_id"], T1=session.strftime("%Y%m%d"), response="json")

    def parse(body):
        rows = body.get("data", [])
        if str(body.get("stat")).upper() != "OK" or len(rows) != 1 or rows[0][0].strip() != row["stock_id"]:
            raise ValueError("Unverified exchange action detail")
        return rows

    record = client.fetch(TWSE_DETAIL, params, parse)[0]
    cash, free, paid = (str(dec(record[k].split()[0].replace(",", ""))) for k in (2, 4, 6))
    return dict(row, cash_per_share=cash, shares_per_thousand=free, paid_share_total=paid,
                action_detail_source=TWSE_DETAIL + "?" + urlencode(params))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--end", type=date.fromisoformat, default=FINAL)
    args = parser.parse_args()
    if not START <= args.end <= FINAL:
        raise ValueError("Exchange evaluation cannot extend beyond the frozen cutoff")
    cfg = load_config(Path("configs/phase1.toml"))
    market, archive = read_snapshot(Path("data/processed") / SNAPSHOT)
    active = {s for s in market.symbols if any(row.symbol == s and
              (row.last_session is None or row.last_session >= START) for row in market.memberships)}
    client = Client(Path("data/oos/official"), cfg, offline=args.offline)
    references, failures, crosscheck, termination = [], {}, {}, []
    for market_code, url in ENDPOINTS.items():
        for year in range(START.year, args.end.year + 1):
            first, end = date(year, 1, 1), min(args.end, date(year, 12, 31))
            stamp = "%Y%m%d" if market_code == "TWSE" else "%Y/%m/%d"
            params = dict(startDate=first.strftime(stamp), endDate=end.strftime(stamp), response="json")
            if market_code != "TWSE":
                params["code"] = ""
            source = url + "?" + urlencode(params)
            try:
                rows = client.fetch(url, params, lambda body: [r for r in extract(body, market_code, year, source)
                                    if r["stock_id"] in active and first <= date.fromisoformat(r["date"]) <= end])
                references.extend(rows)
            except Exception as error:
                failures[f"references/{market_code}/{year}"] = str(error)
    try:
        termination = [row for row in delistings(client, START, args.end, authorized_end=args.end)
                       if row["symbol"] in active]
    except Exception as error:
        failures["termination"] = str(error)
    for day in SPOTS:
        if day > args.end:
            continue
        for venue in EXCHANGES:
            try:
                quotes = exchange_quotes(client, venue, day, authorized_end=args.end)
                for symbol in sorted(active & quotes.keys()):
                    crosscheck.setdefault(symbol, []).append(quotes[symbol])
            except Exception as error:
                failures[f"spot/{venue}/{day}"] = str(error)
    if args.details:
        for i, row in enumerate(references):
            if row["market"] == "TWSE" and row["category"] != "息":
                try:
                    references[i] = details(client, row)
                except Exception as error:
                    failures[f"action/{row['stock_id']}/{row['date']}"] = str(error)
    path = Path("data/oos/exchange.json")
    output = dict(references=references, crosscheck=crosscheck, termination=termination,
                  sources=client.used, failures=failures, end=str(args.end))
    write_json(path, output)
    print(f"{len(references)} auction references, {sum(map(len, crosscheck.values()))} OHLCV comparisons", flush=True)
    print(f"Relevant termination events: {termination!r}; failed requests: {list(failures)}", flush=True)


if __name__ == "__main__":
    main()
