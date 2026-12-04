"""Official Taiwan market inputs for the V3 paper replay. Raw downloads stay local."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
import re
from threading import local
from time import sleep

import pandas as pd
import requests

from twquant.market import Action, Bar, ZERO, dec, limits
from twquant.sources import atomic, write_json


CACHE = Path("data/v3")
START = date(2015, 1, 1)
FINAL = date(2026, 12, 3)
INTRADAY = date(2020, 10, 26)
ETF = ("0050", "00632R")
TWSE = "https://www.twse.com.tw"
TAIFEX = "https://www.taifex.com.tw"
TPEx = "https://www.tpex.org.tw"
VIX = TAIFEX + "/indes/index.aspx/GetStockDayPrices"
PC = "https://openapi.taifex.com.tw/v1/PutCallRatio"
PC_HISTORY = "https://www.bq888.taifex.com.tw/cht/3/pcRatio"
STOCK_DAY = TWSE + "/rwd/zh/afterTrading/STOCK_DAY"
EX_RIGHT = TWSE + "/rwd/zh/exRight/TWT49U"
DIVIDEND = TWSE + "/zh/ETFortune/dividendList"
TWSE_ARCHIVE = "https://wwwc.twse.com.tw"
TWSE_ODD = {True: TWSE_ARCHIVE + "/rwd/zh/afterTrading/TWTC7U",
            False: TWSE_ARCHIVE + "/rwd/zh/afterTrading/TWT53U"}
ETF_NOTICES = {
    "00632R": TWSE + "/zh/ETFortune/announcement?company=A00005&date=20241210&fund=00632R&seq=1&type=other",
    "0050": TWSE + "/zh/ETFortune/announcement?company=A00005&date=20250617&fund=0050&seq=1&type=other",
    "00632R_nav": TWSE + "/zh/ETFortune/announcement?company=A00005&date=20241205&fund=00632R&seq=1&type=value",
}
HTTP = local()
SPLITS = {
    "00632R": (date(2024, 12, 3), date(2024, 12, 11), dec("3.28"), dec("22.96"), 1, 7),
    "0050": (date(2025, 6, 10), date(2025, 6, 18), dec("188.65"), dec("47.16"), 4, 1),
}


def etf_tick(price, *, up=False):
    price = max(dec(".01"), price)
    step = dec(".01") if price < 50 else dec(".05")
    return (price / step).to_integral_value(ROUND_CEILING if up else ROUND_FLOOR) * step


class ETFBar(Bar):
    round_price = staticmethod(etf_tick)


class TableRows(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.rows, self.row, self.cell = [], [], None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        if tag in {"th", "td"}:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"th", "td"} and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        if tag == "tr" and self.row:
            self.rows.append(self.row)


def fetch(key, url, parse, *, params=None, payload=None, form=None, offline=False):
    target = CACHE / "source" / key
    if target.is_file():
        try:
            return parse(target.read_bytes())
        except (KeyError, TypeError, ValueError):
            if offline:
                raise
    if offline:
        raise FileNotFoundError(str(target))
    if not hasattr(HTTP, "session"):
        HTTP.session = requests.Session()
    for attempt in range(3):
        try:
            headers = {"Referer": url.split("/GetStockDayPrices")[0]} if payload is not None else None
            result = HTTP.session.request("POST" if payload is not None or form is not None else "GET", url,
                                          params=params, json=payload, data=form, timeout=12, headers=headers)
            result.raise_for_status()
            parsed = parse(result.content)
            atomic(target, result.content)
            return parsed
        except (requests.RequestException, KeyError, TypeError, ValueError) as error:
            status = error.response.status_code if isinstance(error, requests.HTTPError) else None
            if attempt == 2 or status and 400 <= status < 500 and status != 429:
                raise ValueError(f"{key}: {error}") from error
            sleep(1 + attempt)


def numeric(x):
    return dec(str(x).replace(",", "").strip())


def roc_day(value):
    year, month, day = [int(x) for x in re.findall(r"\d+", value)]
    return date(year + 1911, month, day)


def exchange_day(value):
    return datetime.strptime(re.sub(r"[^\d]", "", str(value)), "%Y%m%d").date()


def price_month(raw):
    data = json.loads(raw)
    if data["stat"] != "OK":
        raise ValueError("TWSE monthly stock table unavailable")
    records = []
    for row in data["data"]:
        day, volume, turnover, op, high, low, close, change, *_ = row
        records.append((roc_day(day), int(numeric(volume)), numeric(turnover),
                        *(numeric(v) for v in (op, high, low, close)),
                        None if "X" in change.upper() else numeric(change)))
    return records


def dividends(raw, symbol):
    all_rows = TableRows(raw.decode("utf-8")).rows
    if not any("除息交易日" in row for row in all_rows):
        raise ValueError("TWSE ETF dividend header missing")
    return [(roc_day(row[2]), roc_day(row[4]), numeric(row[5])) for row in all_rows
            if row[0] == symbol and len(row) >= 6]


def notice(raw, terms):
    page = raw.decode("utf-8")
    if any(term not in page for term in terms):
        raise ValueError("TWSE notice no longer matches the recorded terms")
    return sha256(raw).hexdigest()


def ex_references(end, offline):
    def parse(raw):
        table = json.loads(raw)
        if table["stat"] != "OK":
            raise ValueError("TWSE ex-right price table unavailable")
        return {(roc_day(r[0]), r[1]): (numeric(r[4]), numeric(r[8]), numeric(r[7]))
                for r in table["data"] if r[1] in ETF}

    refs = {}
    for year in range(START.year, end.year + 1):
        refs.update(fetch(f"ex-right-{year}.json", EX_RIGHT, parse, offline=offline,
                          params={"startDate": f"{year}0101", "endDate": f"{year}1231", "response": "json"}))
    return refs


def etf_rows(symbol, months, end, offline, refs):
    def month(day):
        key = f"{symbol}-{day:%Y%m}.json"
        params = {"date": day.strftime("%Y%m%d"), "stockNo": symbol, "response": "json"}
        try:
            return fetch(key, STOCK_DAY, price_month, offline=offline, params=params)
        except ValueError:
            return fetch(key, STOCK_DAY.replace("www.twse", "wwwc.twse"), price_month, offline=offline,
                         params=params | {"date": day.replace(day=15).strftime("%Y%m%d")})

    with ThreadPoolExecutor(max_workers=5) as workers:
        rows = [row for batch in workers.map(month, months) for row in batch if row[0] <= end]
    distributions = fetch(f"{symbol}-dividends-{end.year}.html", DIVIDEND, lambda raw: dividends(raw, symbol),
                          params={"endDate": end.year, "startDate": START.year, "stkNo": symbol}, offline=offline)
    records = {row[0]: row for row in rows}
    if len(records) != len(rows) or len({row[0] for row in distributions}) != len(distributions):
        raise ValueError(f"Duplicate observed ETF data, {symbol}")
    old, resumed, old_close, reference, numerator, denominator = SPLITS[symbol]
    if resumed <= end and (records[old][6] != old_close or resumed not in records
                           or any(old < day < resumed for day in records)):
        raise ValueError(f"ETF split and trading suspension did not reconcile, {symbol}")
    actions = {}
    for ex, pay, amount in distributions:
        if ex <= end:
            if ex not in records or not START <= ex <= pay or amount <= ZERO:
                raise ValueError(f"ETF distribution lacks a valid ex-day or payment, {symbol} {ex}")
            actions[ex] = pay, amount
    output = []
    previous = None
    for day, volume, turnover, op, high, low, close, change in sorted(rows):
        pay, cash = actions.get(day, (None, ZERO))
        if day == resumed:
            base = reference
        elif cash:
            base = refs[day, symbol][0]
            if abs(previous - cash - base) > dec(".05"):
                raise ValueError(f"ETF dividend and official ex-reference differ {symbol} {day}")
        elif change is not None:
            base = close - change
            if previous is not None and abs(base - previous) > dec(".00001"):
                raise ValueError(f"Unexpected ETF reference change {symbol} {day}: {previous} → {base}")
        else:
            raise ValueError(f"Missing official ETF action {symbol} {day}")
        lo, hi = limits(day, base, round_price=etf_tick)
        if cash:
            _, lo, hi = refs[day, symbol]
        if not lo <= low <= op <= high <= hi or not low <= close <= high:
            raise ValueError(f"ETF price outside legal band {symbol} {day}: {lo}, {low}, {high}, {hi}")
        output.append(dict(session=day, symbol=symbol, volume=volume, turnover=str(turnover),
                           open=str(op), high=str(high), low=str(low), close=str(close), reference=str(base),
                           lower=str(lo), upper=str(hi),
                           dividend=str(cash), pay_date=pay, split_n=numerator if day == resumed else 1,
                           split_d=denominator if day == resumed else 1))
        previous = close
    return output


def save_parquet(name, rows):
    buffer = BytesIO()
    pd.DataFrame(rows).to_parquet(buffer, index=False)
    atomic(CACHE / name, buffer.getvalue())


def collect_etfs(end=FINAL, *, offline=False):
    terms = {"00632R": ("22.96", "3.28"), "0050": ("188.65", "47.16"), "00632R_nav": ("22.71",)}
    fingerprints = {symbol: fetch(f"{symbol}-notice.html", url, lambda raw: notice(raw, terms[symbol]),
                                  offline=offline) for symbol, url in ETF_NOTICES.items()}
    months = pd.date_range(START, end, freq="MS").date
    refs = ex_references(end, offline)
    rows = [row for symbol in ETF for row in etf_rows(symbol, months, end, offline, refs)]
    save_parquet("etf.parquet", rows)
    write_json(CACHE / "notices.json", fingerprints)
    return rows


def vix_chart(raw):
    points = json.loads(json.loads(raw)["d"])["TrendData"]
    values = {exchange_day(row["Time"]): float(row["Price"]) for row in points}
    if not values or len(values) != len(points) or min(values.values()) <= 0:
        raise ValueError("TAIFEX VIX chart returned no valid closing observations")
    return values


def pc_api(raw):
    rows = json.loads(raw)
    return {exchange_day(row["Date"]): float(row["PutCallOIRatio%"]) for row in rows}


def pc_html(raw, start, end):
    rows = TableRows(raw.decode("utf-8")).rows
    values = {datetime.strptime(row[0], "%Y/%m/%d").date(): float(numeric(row[6]))
              for row in rows if len(row) == 7 and re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", row[0])}
    if not values or not start <= min(values) <= max(values) <= end:
        raise ValueError("TAIFEX returned no observations for the requested P/C interval")
    return values


def collect_macro(end=FINAL, *, offline=False):
    errors = {}
    try:
        vix = fetch(f"vix-{end}.json", VIX, vix_chart, offline=offline,
                    payload={"syid": "TAIWANVIX", "flag": "MS", "startDate": START.strftime("%Y/%m/%d"),
                             "endDate": end.strftime("%Y/%m/%d")})
    except (requests.RequestException, ValueError, FileNotFoundError) as error:
        vix = {}
        errors["vix"] = str(error)
    try:
        pc = fetch(f"pc-api-{end}.json", PC, pc_api, offline=offline)
    except (requests.RequestException, ValueError, FileNotFoundError) as error:
        pc = {}
        errors["pc-api"] = str(error)

    def window(start):
        last = min(start + timedelta(days=29), end)
        form = {"queryStartDate": start.strftime("%Y/%m/%d"), "queryEndDate": last.strftime("%Y/%m/%d"),
                "doQuery": "1"}
        try:
            result = fetch(f"pc-{start}-{last}.html", PC_HISTORY, lambda raw: pc_html(raw, start, last),
                           offline=offline, form=form)
            return start, result, None
        except (requests.RequestException, ValueError, FileNotFoundError) as error:
            return start, {}, str(error)

    starts = [START + timedelta(days=n) for n in range(0, (end - START).days + 1, 30)]
    with ThreadPoolExecutor(max_workers=5) as workers:
        for start, values, error in workers.map(window, starts):
            for day in values.keys() & pc.keys():
                if abs(pc[day] - values[day]) > .011:
                    raise ValueError(f"TAIFEX P/C records disagree on {day}")
            pc.update(values)
            if error:
                errors[f"pc/{start}"] = error
    out = [dict(session=day, vix=vix.get(day), pc_oi_ratio=pc.get(day)) for day in sorted(vix.keys() | pc.keys())
           if START <= day <= end]
    save_parquet("macro.parquet", out)
    write_json(CACHE / "macro_errors.json", errors)
    return out


def odd_rows(raw, day, venue, symbols):
    parsed = json.loads(raw)
    if parsed["stat"].lower() != "ok" or exchange_day(parsed["date"]) != day:
        raise ValueError("Odd-lot report lacks the requested session")
    if venue == "TWSE":
        table = parsed
        columns = ("證券代號", "成交股數", "成交金額", "當日第一次成交價", "當日最高價",
                   "當日最低價", "當日最後一次成交價")
        single = "成交價"
    else:
        table = parsed["tables"][0]
        columns = ("代號", "成交股數", "成交金額(元)" if day >= INTRADAY else "成交金額",
                   "首筆成交價", "最高", "最低", "最後成交價")
        single = "成交價格(元)"
    fields = list(map(str.strip, table["fields"]))
    if day < INTRADAY:
        columns = (*columns[:3], single, single, single, single)
    indexes = [fields.index(field) for field in columns]
    rows = []
    for raw_row in table["data"]:
        symbol, amount, value, op, high, low, close = [str(raw_row[i]).strip() for i in indexes]
        if symbol not in symbols or int(numeric(amount)) == 0:
            continue
        if not numeric(low) <= min(numeric(op), numeric(close)) <= max(numeric(op), numeric(close)) <= numeric(high):
            raise ValueError(f"Invalid odd-lot OHLC {day} {symbol}")
        rows.append(dict(session=day, symbol=symbol, venue=venue, volume=int(numeric(amount)),
                         turnover=str(numeric(value)), open=str(numeric(op)), high=str(numeric(high)),
                         low=str(numeric(low)), close=str(numeric(close))))
    return rows


def collect_odd(calendar, symbols, *, offline=False):
    errors, records = {}, []

    def report(item):
        day, venue = item
        intraday = day >= INTRADAY
        if venue == "TWSE":
            url = TWSE_ODD[intraday]
            params = {"date": day.strftime("%Y%m%d"), "response": "json"}
        else:
            action = "oddQuote" if intraday else "odd"
            url = TPEx + f"/www/zh-tw/afterTrading/{action}"
            params = {"date": day.strftime("%Y/%m/%d"), "type": "Daily", "response": "json"}
        key = f"odd-{venue}-{day}.json"
        try:
            parse = lambda raw: odd_rows(raw, day, venue, symbols)
            try:
                rows = fetch(key, url, parse, params=params, offline=offline)
            except ValueError:
                if venue != "TWSE" or offline:
                    raise
                rows = fetch(key, url.replace(TWSE_ARCHIVE, TWSE), parse, params=params, offline=offline)
            return key, rows, None
        except (FileNotFoundError, ValueError) as error:
            return key, [], str(error)

    requests_by_day = ((day, venue) for day in calendar if day >= date(2019, 1, 1)
                       for venue in ("TWSE", "TPEx"))
    with ThreadPoolExecutor(max_workers=8) as workers:
        for i, (key, rows, error) in enumerate(workers.map(report, requests_by_day), 1):
            records.extend(rows)
            if error:
                errors[key] = error
            if i % 500 == 0:
                print(f"Odd-lot reports {i}, unavailable {len(errors)}", flush=True)
    save_parquet("odd.parquet", records)
    write_json(CACHE / "odd_errors.json", errors)
    return records
