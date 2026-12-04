"""Cache bounded MOPS notices and extract the issuer's cash/stock declarations."""

import argparse
from datetime import date, datetime, time
from html.parser import HTMLParser
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from twquant.config import HOLDOUT, load_config
from twquant.sources import Client, atomic, write_json
from twquant.universe import EXCHANGES, exchange_quotes, formation_roster, load_universe

INDEX = "https://mops.twse.com.tw/mops/api/t146sb10"
DETAIL = "mopsov.twse.com.tw"
HEADERS = {"User-Agent": "Mozilla/5.0 twquant Phase 1.5",
           "Accept": "application/json, text/html",
           "Content-Type": "application/json",
           "Referer": "https://mops.twse.com.tw/mops/web/t146sb10"}


class DocumentText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def roc_date(value):
    year, month, day = map(int, re.findall(r"\d+", value)[:3])
    return date(year if year > 1911 else year + 1911, month, day)


def notices(raw, year):
    value = json.loads(raw)
    if str(value.get("code")) != "200":
        raise ValueError(value.get("message", "Unknown MOPS response"))
    rows = [row for group in value.get("result") or [] for row in group.get("data", [])]
    if any(roc_date(row[2]).year != year for row in rows):
        raise ValueError("MOPS returned a notice outside the requested year; payload withheld")
    return rows


def parse_notice(raw, row):
    text = DocumentText()
    text.feed(raw.decode("utf-8-sig"))
    compact = re.sub(r"\s+", "", "".join(text.parts))
    day_pattern = r"([0-9]{2,4}年[0-9]{1,2}月[0-9]{1,2}日)"
    effective = re.search(r"除權[/／]除息交易日[：:]" + day_pattern, compact)
    pay_date = re.search(r"現金股利發放日[：:]" + day_pattern, compact)
    dividend = re.search(r"除息[-－]+普通股[：:]每壹股配發現金\(股利\)([0-9.]+)", compact)
    stock = re.search(r"除權[-－]+普通股[：:]每壹股配發股票\(股利\)([0-9.]+)", compact)
    if not effective:
        return None
    session = roc_date(effective[1])
    announced = roc_date(row[2])
    if not announced < session < HOLDOUT:
        return None
    stock_amount = float(stock[1]) if stock else 0.0
    cash_amount = float(dividend[1]) if dividend else 0.0
    if cash_amount and not pay_date:
        return None
    if cash_amount <= 0 and stock_amount <= 0:
        return None
    payout = roc_date(pay_date[1]) if cash_amount else None
    if payout is not None and payout < session:
        return None
    return dict(stock_id=row[0], date=str(announced), AnnouncementDate=str(announced),
                AnnouncementTime="23:59:59", CashExDividendTradingDate=str(session) if cash_amount else "",
                CashDividendPaymentDate=str(payout) if payout else "",
                CashEarningsDistribution=cash_amount, CashStatutorySurplus=0,
                StockExDividendTradingDate=str(session) if stock_amount else "",
                StockEarningsDistribution=stock_amount, source=row[-1])


def report(client, url, params, name, validate, offline):
    f = client.root / "mops" / name
    if f.is_file():
        return validate(f.read_bytes())
    if offline:
        raise FileNotFoundError(f)
    request = Request(url, json.dumps(params).encode() if params else None, HEADERS)
    client.reserve(url)
    with urlopen(request, timeout=25) as response:
        if urlparse(response.url).hostname != urlparse(url).hostname:
            raise ValueError("Unexpected MOPS redirect")
        raw = response.read()
    value = validate(raw)
    atomic(f, raw)
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", default="dev_pool_50")
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    cfg = load_config(Path("configs/phase1.toml"))
    options = load_universe(Path("configs/universe.yaml"))
    offline_client = Client(args.root / "raw", cfg, offline=True)
    session = options["selection"]["formation_session"]
    quotes = {market: exchange_quotes(offline_client, market, session) for market in EXCHANGES}
    selected = formation_roster(quotes, options, args.pool)
    client = Client(args.root / "raw", cfg)
    index = []
    coverage = []
    for market, kind in (("TWSE", "sii"), ("TPEx", "otc")):
        for year in range(2015, 2024):
            parameters = dict(companyId="", marketKind=kind, scopeType="2", dateType="1", dateRangeType="1",
                              firstDate=f"{year-1911}0101", lastDate=f"{year-1911}1231", announcementBasis="0",
                              announcementType="30", sort="1", encodeURIComponent=1, step=1, firstin=1, off=1)
            rows = report(client, INDEX, parameters, f"{market}-{year}.json",
                          lambda raw: notices(raw, year), args.offline)
            index.extend(row for row in rows if row[0] in selected and selected[row[0]] == market
                         and row[-2] != "已撤銷" and ("股利" in row[4] or "除權息" in row[4] or "除息" in row[4]))
            coverage.append(dict(market=market, year=year, rows=len(rows), source=INDEX))
    parsed = {}
    exceptions = []
    prior = set()
    for i, row in enumerate(index):
        url = row[-1]
        if url in prior or urlparse(url).hostname != DETAIL or urlparse(url).scheme != "https":
            continue
        prior.add(url)
        name = sha256(url.encode()).hexdigest() + ".html"
        try:
            value = report(client, url, None, name, lambda raw: parse_notice(raw, row), args.offline)
        except (URLError, TimeoutError, UnicodeError, ValueError, OSError) as error:
            exceptions.append(dict(symbol=row[0], published=row[2], reason=type(error).__name__))
            continue
        if value:
            session = value["CashExDividendTradingDate"] or value["StockExDividendTradingDate"]
            parsed[row[0], session] = value
        if i % 30 == 0:
            print(i, len(index), len(parsed), flush=True)
    write_json(args.out, dict(issuer_notices=list(parsed.values()), issuer_notice_index=coverage,
                             issuer_notice_errors=exceptions))
    print("Official issuer declarations", len(parsed), "source errors", len(exceptions))


if __name__ == "__main__":
    main()
