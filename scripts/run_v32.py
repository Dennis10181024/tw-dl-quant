"""Collect, audit and build the V3.2a ranking dataset without training a model."""

import argparse
from collections import Counter
from datetime import date
from pathlib import Path
import sys
from time import sleep

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data_collector.monthly_revenue import FIRST, shift_month
from data_collector.v32_financials import (
    FINANCIAL_END, FINANCIAL_START, MOPS_INCOME, MOPS_SAMPLE, finmind_filings, mops_spot_checks, parse_mops,
)
from data_collector.v32_mops_archive import collect_archive, read_archive
from data_collector.v32_rights import review_missing_rights
from data_collector.v32_universe import (
    ARTIFACTS, ROOT, FINAL, START, candidate_source, collect_and_verify, collect_formation, filing_rows,
    load_json, merge_accepted, prior_requests,
)
from ml_dataset.ranking_dataset_v32 import build_dataset_v32, build_panel_v32, save_bundle_v32
from oos.window import evaluation_config
from portfolio.v3_data import verified_market
from twquant.sources import Client, QuotaExceeded, SourceError, atomic, write_json


def markdown(path, lines):
    atomic(path, ("\n".join(lines) + "\n").encode("utf-8-sig"))


def month_values(rows, symbol):
    values = {}
    for row in rows:
        month = date(int(row["revenue_year"]), int(row["revenue_month"]), 1)
        value = int(row["revenue"])
        if (str(row["stock_id"]) != symbol or shift_month(month, 1) != date.fromisoformat(row["date"][:10])
                or month in values and values[month] != value):
            raise ValueError(f"Monthly revenue is not a unique point-in-time period for {symbol} {month}")
        values[month] = value
    return values


def fundamentals(cfg, market, *, offline):
    client = Client(ROOT / "raw", cfg, offline=offline)
    prior = prior_requests()
    finance, revenue, errors = {}, {}, {}
    for symbol in market.symbols:
        for name, destination, reader in (
            ("financials", finance, lambda s: finmind_filings(filing_rows(client, s), s)),
            ("revenue", revenue, lambda s: month_values(
                candidate_source(client, prior, "revenue", s, FIRST, FINAL), s)),
        ):
            try:
                destination[symbol] = reader(symbol)
            except (SourceError, ValueError, KeyError, ArithmeticError) as error:
                errors[f"{name}/{symbol}"] = str(error)
                if isinstance(error, QuotaExceeded):
                    client.offline = True
    finmind = set(s for s, records in finance.items() if records)
    fm_revenue = set(s for s, records in revenue.items() if records)
    alternate_finance, alternate_revenue, sources, archive_errors = read_archive(ROOT, market.symbols)
    archive_requests = {}
    for filename in ("errors.json", "errors_income.json", "errors_revenue.json"):
        archive_requests.update(load_json(ROOT / "mops_archive" / filename, {}))
    for symbol in set(market.symbols) - finmind:
        if alternate_finance.get(symbol):
            finance[symbol] = alternate_finance[symbol]
    for symbol in set(market.symbols) - fm_revenue:
        if alternate_revenue.get(symbol):
            revenue[symbol] = alternate_revenue[symbol]
    status = dict(finmind_financials=sorted(finmind), finmind_revenue=sorted(fm_revenue),
                  mops_financials=sorted(set(finance)-finmind), mops_revenue=sorted(set(revenue)-fm_revenue),
                  mops_financial_archive_count=sum(k.startswith("income/") for k in sources),
                  mops_monthly_archive_count=sum(k.startswith("revenue/") for k in sources),
                  archive_errors=archive_requests | archive_errors)
    write_json(ROOT / "fundamental_errors.json", errors)
    write_json(ROOT / "fundamental_sources.json", status | {"mops_sha256": sources})
    return finance, revenue, errors, status


def collect_mops():
    for symbol, venue in MOPS_SAMPLE.items():
        for quarter in (2, 3, 4):
            path = ROOT / "mops" / f"{symbol}-2024Q{quarter}.html"
            if path.is_file():
                continue
            form = dict(co_id=symbol, year="113", season=f"0{quarter}", TYPEK=venue, step="1",
                        firstin="1", isnew="false", report_id="C")
            try:
                result = requests.post(MOPS_INCOME, data=form, timeout=15)
                result.raise_for_status()
                parse_mops(result.content, quarter)
                atomic(path, result.content)
            except (requests.RequestException, ValueError) as error:
                print(f"MOPS {symbol} 2024Q{quarter}: {type(error).__name__}", flush=True)
            sleep(1)


def universe_report(base, market, book, state, source_errors, *, bundle=None):
    done = {s: state.get(s, {"result": "pending", "reason": ["尚未完成資料取得或驗收"]})
            for s in book.get("candidates", {})}
    new = sorted(s for s, row in done.items() if row["result"] == "accepted")
    rights_reviews = [row for row in load_json(ROOT / "reviewed.json", {}).get("actions", [])
                      if row.get("kind") == "rights_offering" and row["symbol"] in new]
    terminated = sorted({record.symbol for record in market.memberships if record.last_session is not None})
    levels = Counter(row["result"] for row in done.values())
    lines = ["# V3.2a｜歷史候選母體與資料品質", "",
             "2015–2023 標記為 **Dev**。2024–2026-12-03 標記為 "
             "**Post-Phase3 Verification (Semi-OOS)**。", "",
             f"驗收 **{len(market.symbols)} 檔**，原始 Phase 3 母體 {len(base.symbols)} 檔，"
             f"V3.2 新增 **{len(new)} 檔**。目標至少 120 檔目前{'已達到' if len(market.symbols) >= 120 else '尚未達到'}。",
             f"歷史終止名冊保留 **{len(terminated)} 檔**，代號 {'、'.join(terminated) or '無'}。"
             "終止後不再符合排名資格。", "",
             f"擴充候選共 {len(done)} 檔。排除 {levels['excluded']} 檔，"
             f"等待來源／配額或驗收 {levels['pending'] + levels['deferred']} 檔。", "",
             f"新增股有 {sum(bool(done[s].get('flow_issue')) for s in new)} 檔缺少完整法人來源。"
             "可證的行情及公司行動仍入庫，缺少的法人值保持 NaN。", "",
             f"已通過的新增股票中有 {len(rights_reviews)} 筆逐事件核對的有償增資。"
             "公告網址、原股東現金股利與價格界線見 v32_universe_audit.json。", "",
             "## 最初可見日與流動性", "",
             "每個形成年度以第一個 20 交易日窗的最後一日擷取兩所普通股歷史報價。"
             "先按官方當日成交金額各取上市 30 檔、上櫃 22 檔候選，移除原 44 檔後計入名次。"
             "再以該日及之前合計 20 個交易日的原始成交金額複核日均 5,000 萬元及收盤至少 15 元。"
             "入選自下一市場交易日開始生效，較早行情只作已知歷史暖機。", "",
             "帶日期的交易所原始報價和終止名單用來檢查真正可見的名冊；"
             "尾端品質缺漏可能使整檔排除，仍有資料可得性選擇偏差。"
             "新 cohort 的 2024 起行情未進入 Phase 3 的 44 檔評估。聯合母體與切分一律保留 Semi-OOS 標記。", "",
             "| 交易所／錨點 | 取得報價 | 普通股報價 | 通過價格預篩 |", "|---|---|---:|---:|"]
    for key, view in book.get("coverage", {}).items():
        lines.append(f"| {key} | {'是' if view['available'] else '否'} | {view['ordinary_quotes']} | "
                     f"{view.get('price_prefilter', 0)} |")
    lines.extend(["", "## 逐檔驗收", "",
                  "| 代號 | 分類 | 進入日期／狀態 | 阻擋數 | 來源、原因或終止日 |",
                  "|---|---|---|---:|---|"])
    first = {}
    for record in base.memberships:
        first.setdefault(record.symbol, record)
    for symbol in base.symbols:
        row = first[symbol]
        lines.append(f"| {symbol} | original_44 | {row.first_session} | 0 | "
                     f"{str(row.last_session) if row.last_session else '原始 Phase 3 驗收'} |")
    for symbol, row in done.items():
        member, findings = row.get("membership", {}), row["reason"]
        status = {"accepted": "通過", "excluded": "排除", "pending": "待驗收", "deferred": "延後"}[row["result"]]
        first = member.get("first_session") or row.get("qualified_at") or "—"
        text = (findings[0] if findings else
                f"官方 OHLCV 對照 {row['crosscheck']['matches']} 日，法人 {row['counts']['flows']} 日，"
                f"終止 {member.get('last_session') or '—'}")
        lines.append(f"| {symbol} | new_v32 | {first}／{status} | {len(findings)} | "
                     f"{text.replace('|', '/').replace(chr(10), ' ')} |")
    lines.extend(["", "完整逐檔阻擋列表與錨點見 v32_universe_audit.json。"
                  "開盤參考價依官方除權息資料或已核對前收，現金股利仍要核對發行人金額及支付日。"
                  "有償增資經兩所歷史公告與發行人資料對照，回放依未認購處理，已核對的同日現金股利照常入帳。"
                  "缺法人或財報仍保留缺值記號。", ""])
    if source_errors:
        lines.extend(["## 官方資料缺段", "", *[f"- {key} {error}" for key, error in source_errors.items()], ""])
    quota = load_json(ROOT / "quota.json", {})
    if quota:
        lines.extend([f"來源續跑狀態。{quota['reason']}。已完成的逐股 Parquet 與原始回應可重用。", ""])
    if bundle:
        lines.extend(["## 排名資料包", "",
                      f"{bundle['rows']:,} 筆特徵，{bundle['labelled_rows']:,} 筆有效標籤。"
                      f"其中新增股標籤 {bundle['newly_added_labelled_rows']:,} 筆。"
                      "60 個交易日持有，以前收訊號次日與第 61 日的開盤評估，"
                      "同日可成交股票等權均值為超額基準。開發期標籤於 2023 年底截斷。", "",
                      "投信因子以完整的尾隨 20／60 個交易日加總淨買超並除以該期間平均原始成交量。"
                      "同向欄位取同號外資及投信 20 日合計，其餘已觀測的異向取零，再於同日做橫截面排名。"
                      "四個總經欄位由訓練折的唯一訊號日期估計尺度，須經 fold_features 套用。", "",
                      "| 年度 | 分段 | 訓練 | 驗證 | 可預測 | 新增股驗證 |",
                      "|---|---|---:|---:|---:|---:|"])
        lines.extend(f"| {row['year']} | {row['period']} | {row['train']} | {row['validation']} | "
                     f"{row['predict']} | {row['new_validation']} |" for row in bundle["fold_counts"])
        lines.extend(["", "執行 scripts/run_v32.py 的 collect-universe、collect-fundamentals、"
                      "collect-mops-archive 後以 build 重建。行情、發行人原始快取及本機 NPZ 與輸出指紋分開保存。"])
    markdown(ARTIFACTS / "v32_universe_quality.md", lines)
    write_json(ARTIFACTS / "v32_universe_audit.json",
               dict(accepted=len(market.symbols), original_44=list(base.symbols), newly_added=new,
                    terminated=terminated, venue_coverage=book.get("coverage", {}), errors=source_errors | book.get("errors", {}),
                    candidates=done, quota=quota, reviewed_paid_rights=rights_reviews))


def financials_report(market, finance, revenue, errors, status):
    checks = mops_spot_checks(finance, ROOT / "mops")
    release_count = sum(q.released is not None for qset in finance.values() for q in qset)
    with_rows = sum(bool(qset) for qset in finance.values())
    lines = ["# V3.2a｜季度財報與月營收點時驗收", "",
             "2015–2023 為 **Dev**，2024–2026-12-03 為 **Post-Phase3 Verification (Semi-OOS)**。", "",
             f"母體 {len(market.symbols)} 檔。季報請求自 2013-Q4 至 2026-Q3，"
             f"FinMind 有資料 {len(status['finmind_financials'])} 檔，MOPS 歷史彙總替補 "
             f"{len(status['mops_financials'])} 檔。兩來源合計 {with_rows} 檔、"
             f"{sum(map(len, finance.values())):,} 個財報觀測。"
             f"其中 {release_count} 個有可解析的供應商實際公告日。", "",
             "月營收在次月 10 日之後第一個 TWSE 交易日生效。"
             "季度依 5 月 15 日、8 月 14 日、11 月 14 日及次年 3 月 31 日後首個交易日生效。"
             "28xx／58xx／60xx 以 8 月 31 日做 Q2 保守界線。"
             "有有效發布日時取兩者較晚。當期缺報不以前一季代補。"
             "未取得實際發布日的金控 Q1／Q3，另等到金管會 60 日補報上限之後的首個交易日。", "",
             "FinMind 綜合損益欄位按單季處理。MOPS Q2／Q3 使用單季欄並保留同份累計欄供對照。"
             "Q4 的金額以年報減前九個月，EPS 差額只用於獨立一致性抽查。"
             "累計資料以明示期間基準正規化，EPS 若無獨立單季值或固定分母證據則留缺。"
             "季比、年比須有對應期資料。EPS 與營益增幅先驗固定截尾至 [-5, 5]，"
             "EPS 年增分母至少 0.5。會計欄位不適用時保留 NaN 及觀測遮罩。", "",
             "FinMind 當前配額沒有覆蓋到的發行人，以 MOPS 官方累計損益彙總補進量綱可確認的欄位。"
             "MOPS 累計 EPS 缺少可核定單季分母時保留缺值。"
             f"實際快取 {status['mops_financial_archive_count']} 份損益及 "
             f"{status['mops_monthly_archive_count']} 份月營收彙總。", "",
             "這批 API 原始資料可能回溯修訂，且部分觀測無原始發布版本。截止規則可防範提早使用期別，"
             "逐檔原始發表時間與歷史重編版本仍未驗收。", "",
             "[證券交易法第 36 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=G0400001&flno=36) · "
             "[金管會金控申報令](https://law.fsc.gov.tw/LawContent.aspx?id=GL000473) · "
             "[FinMind 綜合損益](https://finmind.github.io/tutor/TaiwanMarket/Fundamental/) · "
             "[MOPS 歷史綜合損益表](https://mopsov.twse.com.tw/mops/web/t164sb04)", "",
             "## MOPS 官方抽查", "",
             "| 代號 | 期別 | MOPS 單季營業利益（元） | FinMind 同欄 | MOPS EPS | FinMind EPS | 四欄狀態 |",
             "|---|---|---:|---:|---:|---:|---|"]
    for row in checks:
        source, observed = row.get("official", {}), row.get("actual", {})
        lines.append(f"| {row['symbol']} | {row['period']} | {source.get('operating_income', '—')} | "
                     f"{observed.get('operating_income', '—')} | {source.get('eps', '—')} | "
                     f"{observed.get('eps', '—')} | {row['result']} |")
    lines.extend(["", "## 逐檔覆蓋", "",
                  "| 代號 | 季報來源 | 取得季度 | 最早季 | 最晚季 | 月營收來源與筆數 |", "|---|---|---:|---|---|---|"])
    for symbol in market.symbols:
        periods = {f.period for f in finance.get(symbol, ())}
        fin = "FinMind" if symbol in status["finmind_financials"] else "MOPS" if periods else "缺值"
        rev = "FinMind" if symbol in status["finmind_revenue"] else "MOPS" if revenue.get(symbol) else "缺值"
        lines.append(f"| {symbol} | {fin} | {len(periods)} | {min(periods, default='—')} | "
                     f"{max(periods, default='—')} | {rev} {len(revenue.get(symbol, {}))} |")
    if errors:
        lines.extend(["", "## 缺漏與待續抓", "", *[f"- {key} {value}" for key, value in errors.items()]])
    if status["archive_errors"]:
        lines.extend(["", "### MOPS 缺段與不一致", "",
                      *[f"- {key} {value}" for key, value in status["archive_errors"].items()]])
    final_checks = [dict(r, actual={k: v if v == v else None for k, v in r.get("actual", {}).items()}) for r in checks]
    markdown(ARTIFACTS / "v32_financials_quality.md", lines)
    return dict(fundamentals_received=with_rows, source_errors=errors, official_spot_checks=final_checks,
                fundamental_sources=status,
                monthly_received=sum(bool(v) for v in revenue.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("formation", "collect-universe", "review-rights", "collect-fundamentals",
                                           "collect-mops-archive", "build", "reports"))
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--max-candidates", type=int)
    args = parser.parse_args()
    if args.max_candidates is not None and args.max_candidates < 1:
        parser.error("--max-candidates must be positive")
    cfg, base = verified_market()
    if args.action == "review-rights":
        review_missing_rights(cfg, offline=args.offline)
        return
    if args.action == "formation":
        print(len(collect_formation(cfg, base, offline=args.offline)))
        return
    if args.action == "collect-mops-archive":
        if args.offline:
            parser.error("MOPS archive collection requires online access")
        collect_archive(ROOT, cfg)
        return
    if args.action == "collect-universe":
        state, _, _ = collect_and_verify(cfg, base, offline=args.offline, max_candidates=args.max_candidates)
        print(f"New market snapshots {sum(r['result'] == 'accepted' for r in state.values())}")
        return
    state = load_json(ROOT / "universe_checkpoint.json", {})
    book = load_json(ROOT / "formation.json", {})
    market = merge_accepted(base, state)
    if args.action != "build":
        universe_report(base, market, book, state, load_json(ROOT / "exchange.json", {}).get("errors", {}))
    if args.action == "collect-fundamentals" and not args.offline:
        collect_mops()
    finance, revenue, errors, status = fundamentals(cfg, market,
                                                     offline=args.offline or args.action in {"build", "reports"})
    audit = financials_report(market, finance, revenue, errors, status)
    if args.action != "build":
        return
    cfg = evaluation_config(cfg, FINAL)
    panel = build_panel_v32(cfg, market, revenue, finance)
    data, folds = build_dataset_v32(cfg, market, panel)
    info = save_bundle_v32(ARTIFACTS, data, folds, market, base.symbols, audit)
    universe_report(base, market, book, state, load_json(ROOT / "exchange.json", {}).get("errors", {}), bundle=info)
    print(f"{len(market.symbols)} symbols; {info['labelled_rows']:,} labelled; "
          f"{info['newly_added_labelled_rows']:,} newly added labelled rows", flush=True)
    for row in info["fold_counts"]:
        print(row, flush=True)


if __name__ == "__main__":
    main()
