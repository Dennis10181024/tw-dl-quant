"""Collect bounded issuer-month observations for Phase 2.5."""

from datetime import date
from pathlib import Path

from twquant.sources import Client, QuotaExceeded, SourceError, atomic, write_json


DATASET = "TaiwanStockMonthRevenue"
FIRST, LAST = date(2014, 2, 1), date(2023, 12, 31)
FIRST_MONTH, LAST_MONTH = date(2014, 1, 1), date(2023, 12, 1)
FINMIND_DOC = "https://github.com/FinMind/FinMind-Doc/blob/master/docs/tutor/TaiwanMarket/Fundamental.md"
ACT = "https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=G0400001&flno=36"
TSMC = "https://investor.tsmc.com/chinese/monthly-revenue/2023"
MOPS = "https://mopsov.twse.com.tw/nas/t21/sii/t21sc03_112_{}_0.html"
AUDITED_2330 = {10: (243_202_811, 243_203), 11: (206_026_179, 206_026)}


def shift_month(month, offset):
    year, zero_month = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, zero_month + 1, 1)


def parse_revenue(rows, symbol):
    revenue = {}
    for row in rows:
        month = date(int(row["revenue_year"]), int(row["revenue_month"]), 1)
        source_date = date.fromisoformat(row["date"])
        value = int(row["revenue"])
        if (str(row["stock_id"]) != symbol or not FIRST_MONTH <= month <= LAST_MONTH
                or not FIRST <= source_date <= LAST or source_date != shift_month(month, 1)):
            raise ValueError(f"Unexpected monthly revenue row for {symbol} {month}")
        if month in revenue and revenue[month] != value:
            raise ValueError(f"Conflicting observations for {symbol} {month}")
        revenue[month] = value
    return revenue


def collect(cfg, symbols, raw: Path, *, offline=False):
    client = Client(raw, cfg, offline=offline)
    values, errors = {}, {}
    for symbol in symbols:
        try:
            rows = client.finmind(DATASET, symbol, FIRST, LAST)
            values[symbol] = parse_revenue(rows, symbol)
        except QuotaExceeded as error:
            errors[symbol] = str(error)
            client.offline = True
        except (SourceError, ValueError, KeyError) as error:
            errors[symbol] = str(error)
    return values, errors, client.used


def write_quality(path, values, errors, sources, market):
    symbols = market.symbols
    expected = [shift_month(FIRST_MONTH, i) for i in range(119)]
    tsmc = values.get("2330", {})
    total = sum(len(rows) for rows in values.values())
    lines = [
        "# Phase 2.5｜月營收資料驗收", "",
        f"固定股票池 {len(symbols)} 檔。成功回應 {len(values)} 檔，共 {total:,} 筆月份觀測。",
        "FinMind 的 `date` 是營收月份的次月 1 日。請求止於 2023-12-31，因此能取得 2014-01 至 "
        "2023-11 的期別。2023-12 對應 2024-01-01 的供應商索引，44 檔統一列為封存，未發出該日期請求。", "",
        "每月資料自營收次月 10 日之後第一個 TWSE 交易日的收盤特徵才可用。"
        "FinMind 的索引日期或資料庫建立日期均無法證明實際申報時間。歷史版本、延遲申報和更正日期未逐筆驗證。"
        "若應有最新月份缺值，保留 NaN 及缺值旗標，避免沿用過期財報。", "",
        f"[FinMind 欄位說明]({FINMIND_DOC}) · [證券交易法第 36 條]({ACT})", "",
        "## 逐檔覆蓋", "",
        "| 代號 | 取得月份 | 未取得月份（至 2023-11） |",
        "|---|---:|---|",
    ]
    for symbol in symbols:
        rows = values.get(symbol, {})
        missing = [str(month)[:7] for month in expected if month not in rows]
        lines.append(f"| {symbol} | {len(rows)} | " +
                     ("、".join(missing) if len(missing) < len(expected) else "2014-01 至 2023-11") +
                     (" |" if missing else "無 |"))
    for symbol in ("2833", "3474"):
        last_bar = max((day for day, stock in market.bars if stock == symbol), default=None)
        lines.append(f"\n{symbol} 留在母體與覆蓋表。快照最後一筆價格為 {last_bar or '無'}，只有合資格行情日可用於排名。")
    nonpositive = [(symbol, str(month)[:7]) for symbol, months in values.items()
                   for month, revenue in months.items() if revenue <= 0]
    if nonpositive:
        lines.append("\n保留零或負營收觀測。對應基期分母非正時成長比率留空。期別為 "
                     + "、".join(f"{symbol} {month}" for symbol, month in nonpositive) + "。")
    lines += ["", "## 獨立抽查", "",
              "比對公開資訊觀測站歷史彙總表的 2330 當月營收，以及台積電投資人關係頁的百萬元金額。"
              "彙總表提供金額比對，未提供每筆歷史申報或更正的時間。"]
    for month, (mops_thousands, issuer_millions) in AUDITED_2330.items():
        period = f"2023-{month}"
        value = tsmc.get(date(2023, month, 1))
        if value is None:
            lines.append(f"- {period} 無供應商觀測，無法核對。")
        else:
            matches = value == mops_thousands * 1000 and round(value / 1_000_000) == issuer_millions
            lines.append(f"- {period} FinMind {value:,} 元，MOPS {mops_thousands:,} 千元，"
                         f"發行人 {issuer_millions:,} 百萬元，單位轉換後{'一致' if matches else '不一致'}。 "
                         f"[MOPS {period} 彙總表]({MOPS.format(month)})")
    lines += [f"\n[台積電 2023 年每月營業額]({TSMC})", "",
              f"含原始回應 SHA-256 的可重現請求共 {len(sources)} 筆。"]
    for symbol, error in errors.items():
        lines.append(f"- {symbol} 請求或驗證失敗。{error}")
    atomic(path, ("\n".join(lines) + "\n").encode("utf-8-sig"))
    return dict(rows=total, symbols_with_response=len(values),
                symbols_with_rows=sum(bool(v) for v in values.values()), errors=errors,
                sources={item["parameters"]["data_id"]: item["sha256"] for item in sources})
