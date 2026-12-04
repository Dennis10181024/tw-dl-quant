"""Validate, train, or evaluate the frozen V3.2b protocol."""

import argparse
from collections import Counter
from sys import exit

import requests

from data_collector.v3_macro_etf import CACHE, INTRADAY
from data_collector.v32_universe import ARTIFACTS, ROOT, FINAL, load_json
from ml_dataset.ranking_dataset_v32 import build_panel_v32, load_bundle_v32
from models.train_v32 import MIN_STOCKS, UniverseGate, require_universe, train
from oos.window import evaluation_config
from portfolio.v3_evaluation import write_markdown
from portfolio.v32_evaluation import SECTOR_FIELDS, SECTOR_URLS, evaluate, stock_input
from twquant.sources import atomic, write_json


def gate_report(folder, data, meta, error):
    book = load_json(folder / "v32_universe_audit.json", {})
    state = load_json(ROOT / "universe_checkpoint.json", book.get("candidates", {}))
    counts = Counter(row["result"] for row in state.values())
    verified = len(set(data["symbols"]))
    quota = load_json(ROOT / "quota.json", book.get("quota", {}))
    eligible_dates = [d for d in data["dates"] if str(INTRADAY) <= d <= str(FINAL)]
    archive = {venue: sum((CACHE / "source" / f"odd-{venue}-{day}.json").is_file() for day in eligible_dates)
               for venue in ("TWSE", "TPEx")}
    report = dict(status="blocked_by_universe_gate", readiness="NO-GO", reason=str(error),
                  accepted=verified, required=MIN_STOCKS, missing=max(0, MIN_STOCKS - verified),
                  previous_phase_stocks=int((~data["symbol_is_new"]).sum()), new_stocks=int(data["symbol_is_new"].sum()),
                  deferred=counts["deferred"], excluded=counts["excluded"], candidate_checkpoint_accepted=counts["accepted"],
                  fit=None, results=None, dev_selection=None, end=str(FINAL), bundle_sha256=meta["bundle_sha256"],
                  quota=quota, intraday_source_files=archive, intraday_sessions=len(eligible_dates))
    write_json(folder / "v32_report.json", report)
    lines = ["# V3.2b｜資料門檻與試單審查", "", "**真金白銀 NT$10,000 試單：NO-GO**。", "",
             f"已驗證資料包 **{verified}／{MIN_STOCKS} 檔**，原 44 檔加新增 {report['new_stocks']} 檔。"
             f"正式門檻仍差 **{report['missing']} 檔**。",
             f"逐股續抓狀態已有 {counts['accepted']} 檔新股通過，{counts['deferred']} 檔延後，"
             f"{counts['excluded']} 檔因資料品質或流動性遭排除。"
             "有新通過的本機行情時，仍須重建並核對排名資料包後才能開始訓練。", "",
             "## 實驗狀態", "",
             "| 區段 | NT$10,000 | NT$500,000 |", "|---|---|---|",
             "| Dev (2019–2023) | 未執行 | 未執行 |",
             "| Semi-OOS (2024–2026-12-03) | 未執行 | 未執行 |",
             "| New-Stocks-Only Pure OOS (2024–2026) | 未執行 | 未執行 |", "",
             "V3.2b 未開始正式重訓、四架構比較、控制組、滑價敏感度或產業歸因。"
             "沒有實測績效、勝出架構或可用於券商委託的股數。", "",
             f"盤中零股的現存來源檔覆蓋為 TWSE {archive['TWSE']}／{len(eligible_dates)} 日，"
             f"TPEx {archive['TPEx']}／{len(eligible_dates)} 日。實際委託成交率與滑價仍待驗收。", "",
             "## 已固定的實驗規則", "",
             "- 總經採 TAIEX 低於 SMA200 連續 5 日進入 BEAR_DEFENSE，高於 3 日回到 BULL；配置在次交易日生效。"
             "  CoreSat 與 FullActive 各有 Slow-Bear 與 Always-On，BEAR_DEFENSE 目標曝險 35%。",
             "- 零股使用國泰帳戶假設 2.8 折、每筆 1 元下限及 25 bps 每邊滑價，敏感度 15／25／35 bps。"
             "  股票及 0050 賣稅分別為 0.3% 和 0.1%，現金使用既有 T+2 帳本。",
             "- 架構以 Dev 淨報酬選定。新股診斷使用凍結的原股訓練樣本，回放只有新增股與現金。",
             "- V3.2b 僅做多股票及 0050。V3.1 資料證據仍保留。", "",
             "V3.1 可追溯數值。Semi-OOS 的 GREEN 為 329／707 日（46.53%）。"
             "NT$10,000 的 V3-B 年換手 943.5%。V3-C 四條路徑淨報酬均低於 V3-B，"
             "但 Semi-OOS NT$500,000 的 MDD 從 V3-B 的約 -30.90% 到 V3-C 的約 -30.88%。", "",
             "## 續抓與重建", ""]
    if quota.get("reason"):
        lines.extend([f"最後留存的來源阻擋為 `{quota['reason']}`。", ""])
    lines.extend(["逐股驗收及公告缺段見 [V3.2a 母體驗收](v32_universe_quality.md) 與 "
                  "[V3.2a 財報驗收](v32_financials_quality.md)。", "",
                  "[FinMind 配額說明](https://finmind.github.io/api_usage_count/) · "
                  "[國泰台股費率](https://www.cathaysec.com.tw/cathaysec/Products/TradeFee/TWS.aspx?app_action=1)"])
    write_markdown(folder / "v32_report.md", lines)


def sectors():
    for venue, url in SECTOR_URLS.items():
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list) or not any(all(key in row for key in SECTOR_FIELDS[venue]) for row in rows):
            raise ValueError(f"Unexpected {venue} issuer sector schema")
        atomic(ROOT / "sector" / f"{venue}.json", response.content)
        print(f"{venue} {len(rows)} issuer rows", flush=True)


def pending_report(folder, meta):
    path = folder / "v32_report.json"
    existing = load_json(path, {})
    if existing.get("status") == "evaluated_paper_only" and existing.get("bundle_sha256") == meta["bundle_sha256"]:
        return
    report = dict(status="ready_for_training", readiness="NO-GO", universe=len(meta["symbols"]),
                  bundle_sha256=meta["bundle_sha256"], end=str(FINAL), model_diagnostics=None, results=None)
    write_json(path, report)
    write_markdown(folder / "v32_report.md", [
        "# V3.2b｜資料門檻與試單審查", "", "**真金白銀 NT$10,000 試單：NO-GO**。", "",
        f"{report['universe']} 檔已通過資料門檻（至少 {MIN_STOCKS} 檔），最新已驗證收盤 {FINAL}。"
        "正式八折重訓與投組驗收尚未產出。", "",
        "後續固定評估 Dev (2019–2023)、Semi-OOS (2024–2026-12-03) 與 New-Stocks-Only Pure OOS (2024–2026)。"
        "NT$10,000／500,000 的績效與架構結論須由正式回放提供。", "",
        "[V3.2a 母體驗收](v32_universe_quality.md) · [V3.2a 財報驗收](v32_financials_quality.md)",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "train", "evaluate", "all", "sectors"))
    args = parser.parse_args()
    if args.action == "sectors":
        sectors()
        return 0
    data, folds, meta = load_bundle_v32(ARTIFACTS)
    try:
        require_universe(data, folds, meta)
    except UniverseGate as error:
        gate_report(ARTIFACTS, data, meta, error)
        print(error, flush=True)
        return 2
    print(f"V3.2b universe gate passed with {len(data['symbols'])} stocks", flush=True)
    pending_report(ARTIFACTS, meta)
    del data, folds
    if args.action in {"train", "all"}:
        from run_v32 import fundamentals

        cfg, stocks = stock_input()
        cfg = evaluation_config(cfg, FINAL)
        filings, revenue, _, _ = fundamentals(cfg, stocks, offline=True)
        panel = build_panel_v32(cfg, stocks, revenue, filings)
        train(ARTIFACTS, cfg, stocks, panel)
    if args.action in {"evaluate", "all"}:
        evaluate(ARTIFACTS)
    return 0


if __name__ == "__main__":
    exit(main())
