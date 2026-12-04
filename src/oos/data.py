"""Apply the existing exchange normalization to a separately verified extension."""

from collections import Counter
from datetime import date
from hashlib import sha256
import json
from pathlib import Path

from data_collector.monthly_revenue import DATASET, FIRST, LAST, parse_revenue, shift_month
from oos.collect import FINAL, START, load_download
from oos.window import evaluation_config
from twquant.data import normalize
from twquant.market import Market
from twquant.sources import Client, SourceError, atomic, write_json


QUALITY = Path("artifacts/oos/oos_data_quality.md")
BASE_REVIEW = Path("configs/phase3_reviewed.json")


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def optional_json(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def membership_rows(market):
    return [dict(symbol=row.symbol, first_session=str(row.first_session),
                 last_session=str(row.last_session) if row.last_session else None,
                 known_at=row.known_at.isoformat(),
                 exit_announced_at=row.exit_announced_at.isoformat() if row.exit_announced_at else None,
                 source="Verified development snapshot 740590ab7ad54886d15c")
            for row in market.memberships]


def warm_price(day, symbol, bar):
    return dict(date=str(day), stock_id=symbol, open=str(bar.open), max=str(bar.high), min=str(bar.low),
                close=str(bar.close), Trading_Volume=bar.volume, Trading_money=str(bar.turnover))


def take_after(table, after):
    return {key: value for key, value in table.items() if (key[0] if isinstance(key, tuple) else key) > after}


def append_market(development, extension):
    previous = development.calendar[-1]
    fields = ("bars", "flows", "index", "benchmark", "actions", "status")
    values = {k: getattr(development, k) | take_after(getattr(extension, k), previous) for k in fields}
    return Market(development.calendar + tuple(d for d in extension.calendar if d > previous),
                  development.symbols, **values, memberships=extension.memberships)


def revenues(cfg, symbols, raw, until):
    client = Client(Path("data/raw"), cfg, offline=True)
    result, new, errors = {}, Counter(), []
    for symbol in symbols:
        try:
            result[symbol] = parse_revenue(client.finmind(DATASET, symbol, FIRST, LAST), symbol)
        except (SourceError, ValueError, KeyError) as error:
            errors.append(f"{symbol}: development revenue cache {error}")
            result[symbol] = {}
    for row in raw:
        try:
            symbol = str(row["stock_id"])
            month = date(int(row["revenue_year"]), int(row["revenue_month"]), 1)
            index = date.fromisoformat(row["date"])
            if (symbol not in result or not START <= index <= until or shift_month(month, 1) != index
                    or month in result[symbol]):
                raise ValueError(f"Unexpected or repeated point-in-time revenue {symbol} {month}")
            result[symbol][month] = int(row["revenue"])
            new[symbol] += 1
        except (ValueError, KeyError) as error:
            errors.append(str(error))
    return result, dict(new), errors


def write_quality(evidence, path=QUALITY):
    q = evidence["quality"]
    lines = ["# Phase 3｜樣本外資料品質查核", "",
             f"預先登記範圍 {START} 至 {evidence['requested_end']}。行情截止 {evidence.get('last_session') or '尚未確認'}。"
             "母體固定沿用 740590ab7ad54886d15c 的 44 檔，2833 和 3474 保有原開發期終止紀錄。", "",
             f"資料閘門為 **{'未通過' if q['critical'] else '通過'}**，阻擋 {len(q['critical'])} 項。"
             "未通過時不產生正式樣本外績效。", "",
             "| 資料 | 筆數 |", "|---|---:|"]
    lines.extend(f"| {key} | {value:,} |" for key, value in evidence["counts"].items())
    lines += ["", "## 開盤基準、缺值與營收", ""]
    if q.get("reference_sources"):
        lines.append("開盤參考價來源為 " + "、".join(f"{k} {n:,} 筆" for k, n in q["reference_sources"].items()) + "。")
    if q.get("missing"):
        lines.append("缺值狀態為 " + "、".join(f"{k} {n:,} 筆" for k, n in q["missing"].items()) + "。")
    lines += ["月營收依次月 10 日之後第一個交易日才進入特徵。公告與更正的逐筆歷史版本未完整取得。"
              "法人缺值保留，不補零。除權息依兩所開盤參考價與 issuer 公開金額及支付日查驗。", "",
              "## 按檔核對", "",
              "| 代號 | 官方行情對照一致 | 差異日 | 新增營收月 |",
              "|---|---:|---|---:|"]
    for symbol in evidence["symbols"]:
        row = q.get("twse_crosscheck", {}).get(symbol, {})
        display = "早於 OOS 終止交易" if row.get("inactive") else "、".join(row.get("mismatches", [])) or "—"
        lines.append(f"| {symbol} | {row.get('matches', 0)} | {display} | "
                     f"{evidence['revenue_by_symbol'].get(symbol, 0)} |")
    lines += ["", "## 來源核對與未決事項", "",
              f"交易所除權息參考價 {evidence['exchange_reference_rows']:,} 筆，"
              f"FinMind 有原始指紋的請求 {evidence['provider_requests']:,} 筆。", ""]
    lines.extend(f"- {item}" for item in q["critical"])
    lines.extend(f"- {item}" for item in evidence.get("notes", []))
    lines += ["", "[FinMind 資料集](https://finmind.github.io/tutor/TaiwanMarket/DataList/) · "
              "[TWSE 除權除息](https://www.twse.com.tw/zh/announcement/ex-right/twt49u.html) · "
              "[TPEx 公開資料](https://www.tpex.org.tw/openapi/) · [公開資訊觀測站](https://mops.twse.com.tw/)"]
    atomic(path, ("\n".join(lines).rstrip() + "\n").encode("utf-8-sig"))


def blank_evidence(symbols, reason):
    return dict(requested_end=str(FINAL), last_session=None, symbols=list(symbols), counts={},
                quality=dict(critical=[reason]), revenue_by_symbol={},
                exchange_reference_rows=0, provider_requests=0)


def verify(cfg, development, manifest, folder, *, forward=False, quality_path=QUALITY, persist=True):
    exchange_path, reviewed_path = (folder / f"{name}.json" for name in ("exchange", "reviewed"))
    if not (folder / "download.json").is_file():
        evidence = blank_evidence(development.symbols, "樣本外來源快取未建置。")
        if persist:
            write_quality(evidence, quality_path)
        return None, {}, evidence
    bundle = load_download(folder)
    requested = date.fromisoformat(bundle["end"])
    if (bundle["symbols"] != list(development.symbols) or not START <= requested
            or not forward and requested > FINAL):
        raise ValueError("The source bundle does not match the registered universe and end date")
    cfg = evaluation_config(cfg, requested)
    warm = development.calendar[-1]
    warm_rows = [warm_price(warm, symbol, development.bars[warm, symbol])
                 for symbol in development.symbols if (warm, symbol) in development.bars]
    tables = bundle["tables"].copy()
    for name, rows in (("calendar", [{"date": str(warm)}]), ("prices", warm_rows),
                       ("benchmark", [{"date": str(warm), "stock_id": "TAIEX", "price": str(development.benchmark[warm])}]),
                       ("index", [{"date": str(warm), "stock_id": "TAIEX", "close": str(development.index[warm][0])}])):
        tables[name] = rows + tables.get(name, [])
    official = optional_json(exchange_path)
    original = optional_json(BASE_REVIEW)
    supplemental = optional_json(reviewed_path)
    reviewed = {name: original.get(name, []) + supplemental.get(name, [])
                for name in original.keys() | supplemental.keys() if name != "crosscheck"}
    crosscheck = {symbol: official.get("crosscheck", {}).get(symbol, []) + checks
                  for symbol, checks in original.get("crosscheck", {}).items()}
    crosscheck = official.get("crosscheck", {}) | crosscheck
    summary = dict(start=str(warm), end=str(requested), symbols=list(development.symbols),
                   memberships=membership_rows(development))
    review = reviewed | {"references": official.get("references", []) + reviewed.get("references", [])}
    source_errors = [f"FinMind {name}：{err}" for name, err in bundle["errors"].items()]
    if not official:
        source_errors.append("兩所開盤參考價及官方行情抽查快取尚未建置")
    if official.get("failures", {}).get("termination"):
        source_errors.append(f"兩所終止交易清單不完整：{official['failures']['termination']}")
    if official.get("termination"):
        verified_exit = {r["symbol"] for r in reviewed.get("memberships", [])}
        source_errors.extend(f"{r['symbol']} {r['effective']}：{r['event']} 尚缺可查核會員資格與公告點時證據"
                             for r in official["termination"] if r["event"] != "transfer"
                             and r["symbol"] not in verified_exit)
    for key, error in official.get("failures", {}).items():
        if key.startswith("references/"):
            source_errors.append(f"交易所 {key}：{error}")
    revenue, coverage, revenue_errors = revenues(cfg, development.symbols, tables.get("revenue", []), requested)
    try:
        extension = normalize(cfg, tables, crosscheck, summary, review)
        market = append_market(development, extension)
        q, counts = summary["quality"], summary["counts"]
        if market.calendar[-1] == warm:
            source_errors.append("來源沒有 2024 年起的已完成交易日")
    except (KeyError, ValueError, ArithmeticError) as error:
        market, q = None, {"critical": [f"資料正規化失敗：{error}"]}
        counts = {name: len(rows) for name, rows in tables.items()}
    q["critical"].extend(source_errors + revenue_errors)
    counts = dict(counts, revenue_months=sum(coverage.values()))
    notes = [f"交易所 {key}：{error}" for key, error in official.get("failures", {}).items()
             if key.startswith(("spot/", "action/"))]
    notes.extend(reviewed.get("notes", []))
    evidence = dict(requested_end=str(requested), last_session=str(market.calendar[-1]) if market else None,
                    symbols=list(development.symbols), quality=q, counts=counts, revenue_by_symbol=coverage,
                    exchange_reference_rows=len(official.get("references", [])), provider_requests=len(bundle["sources"]),
                    notes=notes, development_snapshot=manifest["snapshot"],
                    input_hashes={p.name: file_hash(p) for p in
                                  (folder / "download.json", exchange_path, reviewed_path, BASE_REVIEW) if p.is_file()})
    if persist:
        write_quality(evidence, quality_path)
        write_json(folder / "quality.json", evidence)
        print(f"Quality: {len(q['critical'])} blockers. {quality_path}", flush=True)
    return market, revenue, evidence
