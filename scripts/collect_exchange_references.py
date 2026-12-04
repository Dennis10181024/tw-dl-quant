"""Archive only dated auction reference fields from historical exchange reports."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from datetime import date
from urllib.parse import urlencode
from urllib.request import Request, urlopen

if __package__:
    from .collect_public_notices import roc_date
else:
    from collect_public_notices import roc_date
from twquant.config import load_config
from twquant.market import dec
from twquant.sources import Client, write_json

ENDPOINTS = {
    "TWSE": "https://www.twse.com.tw/rwd/zh/exRight/TWT49U",
    "TPEx": "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ",
}
TWSE_DETAIL = "https://www.twse.com.tw/rwd/zh/exRight/TWT49UDetail"


def extract(body, market, year, source):
    if str(body.get("stat")).upper() != "OK":
        raise ValueError(f"{market} did not supply historical ex-rights results for {year}")
    rows = body["data"] if market == "TWSE" else body["tables"][0]["data"]
    result = []
    for r in rows:
        day = roc_date(r[0])
        if day.year != year:
            raise ValueError("Exchange ex-rights row outside the requested development year")
        if len(r[1]) != 4 or not r[1].isdigit():
            continue
        if market == "TWSE":
            lower, upper, reference, category = r[8], r[7], r[9], r[6]
            cash = r[5] if category == "息" else None
            free = None
            paid = None
        else:
            lower, upper, reference, category, cash, free = r[10], r[9], r[11], r[8], r[13], r[14]
            paid = r[15]
        try:
            prices = [dec(str(s).replace(",", "").strip()) for s in (lower, upper, reference)]
        except ArithmeticError:
            continue
        if min(prices) <= 0 or not prices[0] <= prices[2] <= prices[1]:
            continue
        record = dict(date=str(day), stock_id=r[1], lower=str(prices[0]), upper=str(prices[1]),
                      reference=str(prices[2]), category=category, source=source, market=market,
                      ignore_spread=True)
        for name, item in (("cash_per_share", cash), ("shares_per_thousand", free), ("paid_share_total", paid)):
            if item:
                try:
                    record[name] = str(dec(str(item).replace(",", "").strip()))
                except ArithmeticError:
                    pass
        result.append(record)
    return result


def twse_detail(client, row, offline):
    day = date.fromisoformat(row["date"])
    if not date(2015, 1, 1) <= day < date(2024, 1, 1):
        raise ValueError("TWSE detail is restricted to development dates")
    params = dict(STK_NO=row["stock_id"], T1=day.strftime("%Y%m%d"), response="json")

    def parse(body):
        if str(body.get("stat")).upper() != "OK" or len(body.get("data", [])) != 1:
            raise ValueError("TWSE corporate action detail is unavailable")
        values = body["data"][0]
        if values[0].strip() != row["stock_id"]:
            raise ValueError("TWSE corporate action security mismatch")
        return body["data"]

    client.offline = offline
    values = client.fetch(TWSE_DETAIL, params, parse)[0]
    cash, free, paid = (str(dec(values[k].split()[0].replace(",", ""))) for k in (2, 4, 6))
    return dict(row, cash_per_share=cash, shares_per_thousand=free, paid_share_total=paid,
                action_detail_source=TWSE_DETAIL + "?" + urlencode(params))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--details-from", type=Path, help="Candidate-pool validation manifest")
    args = parser.parse_args()
    cfg = load_config(Path("configs/phase1.toml"))
    client = Client(args.root / "raw", cfg)
    pool = []
    source_records = []
    for market, endpoint in ENDPOINTS.items():
        for year in range(2015, 2024):
            path = args.root / "raw" / "exchange_refs" / f"{market}-{year}-dated-v2.json"
            params = (dict(startDate=f"{year}0101", endDate=f"{year}1231", response="json")
                      if market == "TWSE" else
                      dict(startDate=f"{year}/01/01", endDate=f"{year}/12/31", code="", response="json"))
            source = endpoint + "?" + urlencode(params)
            if path.exists():
                record = json.loads(path.read_bytes())
            elif args.offline:
                raise FileNotFoundError(path)
            else:
                request = Request(source, headers={"User-Agent": "twquant/1.5 public historical audit"})
                client.reserve(endpoint)
                with urlopen(request, timeout=30) as response:
                    raw = response.read()
                # TWSE appends current fundamental columns to historical rows.
                # Keep only the dated auction fields and never cache those columns.
                records = extract(json.loads(raw), market, year, source)
                record = dict(source=source, raw_sha256=sha256(raw).hexdigest(), references=records)
                write_json(path, record)
            pool += record["references"]
            source_records.append(dict(source=record["source"], sha256=record["raw_sha256"],
                                       dated_rows=len(record["references"])))
            print(market, year, len(record["references"]), flush=True)
    detail_issues = []
    if args.details_from:
        manifest = json.loads(args.details_from.read_bytes())
        affected = {tuple(columns[:2]) for message in manifest["quality"]["critical"]
                    if "unresolved corporate action" in message
                    for columns in [message.replace(":", " ", 1).split()] if len(columns) >= 2}
        for index, row in enumerate(pool):
            if row["market"] != "TWSE" or (row["stock_id"], row["date"]) not in affected:
                continue
            try:
                pool[index] = twse_detail(client, row, args.offline)
            except (ValueError, ArithmeticError, OSError, RuntimeError) as error:
                detail_issues.append(dict(stock_id=row["stock_id"], date=row["date"], error=str(error)))
        source_records.extend(client.used)
    write_json(args.out, dict(references=pool, sources=source_records, detail_issues=detail_issues))


if __name__ == "__main__":
    main()
