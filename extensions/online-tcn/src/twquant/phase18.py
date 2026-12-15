"""Reproduce V1 and report the fixed Phase 1.8 experiment on its frozen inputs."""

from collections import Counter, defaultdict
import csv
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

import pyarrow.parquet as pq

from strategies.momentum_vcp import MODES, MomentumExit, build_vcp_inputs, split_lots, v2_portfolio

from .analytics import benchmark_result, csv_file, metrics, trade_record, write_dataset
from .data import read_snapshot
from .engine import AccountDay, run
from .labeling import build_dataset, excursion_summary, outcome, potential_trade, walk_forward
from .market import ZERO, dec
from .sources import atomic, write_json
from .strategy import build_features, trend_pullback

SNAPSHOT = "740590ab7ad54886d15c"
START, BACKTEST_START, END = date(2015, 1, 1), date(2019, 1, 1), date(2023, 12, 31)
V1_MODES = ("A", "B", "C")
REASONS = ("SL", "TP1", "TP2", "Trailing", "TimeExit", "其他")


def text_report(path, sections):
    atomic(path, ("\n".join(sections) + "\n").encode("utf-8-sig"))


def numeric(value, precision=2, percent=False):
    if value is None:
        return "—"
    return f"{value:.{precision}%}" if percent else f"{value:,.{precision}f}"


def rows_from_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def fill_row(fill):
    return dict(asdict(fill), gross=fill.gross, cost=fill.cost, cash_change=fill.cash_change)


def check_archive(path, replay):
    archived = rows_from_csv(path)
    if len(archived) != len(replay):
        raise ValueError(f"V1 replay row count differs from {path}")
    for index, (expected, actual) in enumerate(zip(archived, replay), 2):
        for field, value in actual.items():
            if isinstance(value, Decimal):
                equal = expected[field] != "" and dec(expected[field]) == value
            else:
                equal = expected[field] == ("" if value is None else str(value))
            if not equal:
                raise ValueError(f"V1 replay mismatch in {path}:{index} ({field})")


def usable_v1_labels(root):
    dataset = root / "dataset"
    manifest = json.loads((dataset / "manifest.json").read_bytes())
    if manifest["snapshot"] != SNAPSHOT or manifest["synthetic"]:
        raise ValueError("V1 labels must come from the archived real Phase 1.5 snapshot")
    data = {}
    for kind in ("candidates", "outcomes"):
        path = dataset / f"{kind}.parquet"
        if sha256(path.read_bytes()).hexdigest() != manifest["tables"][kind]["sha256"]:
            raise ValueError(f"V1 data checksum mismatch: {kind}")
        data[kind] = pq.ParquetFile(path).read().to_pylist()
    eligible = {r["candidate_id"] for r in data["candidates"] if r["has_features"]}
    labels = [r for r in data["outcomes"] if r["candidate_id"] in eligible and r["meta_label"] is not None]
    if any(not START <= r["signal_time"].date() <= r["label_end"].date() <= END for r in labels):
        raise ValueError("V1 labels contain a date outside the development period")
    if len(labels) != manifest["complete_label_features"] or len(labels) != 2117:
        raise ValueError("V1 label cohort differs from the 2,117 archived candidates")
    return Counter(row["meta_label"] for row in labels)


def closed_trades(result):
    return [t for t in result.trades if t.net_pnl is not None]


def pnl_table(trades):
    total = len(trades)
    return (total, sum((t.gross_pnl for t in trades), ZERO), sum((t.costs for t in trades), ZERO),
            sum((t.net_pnl for t in trades), ZERO),
            sum(t.net_pnl > 0 for t in trades) / total if total else None)


def decline_reason(trade, fill):
    if fill.reason in {"stop", "stop_gap"}:
        return "Trailing" if trade.stop_trigger == "trailing" else "SL"
    return {"tp1": "TP1", "target": "TP2", "timeout": "TimeExit"}.get(fill.reason, "其他")


def v1_diagnosis(path, results, label_counts, initial):
    lines = [
        "# Phase 1.8｜V1 成本與出場歸因", "",
        f"固定快照 `{SNAPSHOT}`，44 檔歷史股票，回測區間 {BACKTEST_START} 至 {END}。"
        "使用同一引擎重播，並逐欄比對原有成交與交易帳本。", "",
        "逐年以完整部位的最後出場年歸屬損益。交易費包含開倉與各出場手續費、證交稅及滑價。"
        "毛損益含股利，淨勝率按扣成本後整筆部位的損益判定。各年小計以完成的部位計算。", "",
        "| 年 | 版本 | 平倉筆數 | 毛損益（元） | 成本（元） | 淨損益（元） | 淨勝率 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for year in range(2019, 2024):
        for mode in V1_MODES:
            trades = [t for t in closed_trades(results[mode]) if t.exits[-1].session.year == year]
            count, gross, costs, net, rate = pnl_table(trades)
            lines.append(f"| {year} | {mode} | {count} | {numeric(gross)} | {numeric(costs)} | "
                         f"{numeric(net)} | {numeric(rate, percent=True)} |")

    lines += ["", "## 成本拖累", "",
              "| 版本 | 完整部位毛損益（元） | 手續費（元） | 稅（元） | 滑價（元） | 全帳戶毛報酬 | 全帳戶淨報酬 |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for mode, result in results.items():
        trades = closed_trades(result)
        aggregate = metrics(result, initial)
        fee = sum((f.fee for f in result.fills), ZERO)
        tax = sum((f.tax for f in result.fills), ZERO)
        impact = sum((f.impact for f in result.fills), ZERO)
        lines.append(f"| {mode} | {numeric(pnl_table(trades)[1])} | {numeric(fee)} | {numeric(tax)} | "
                     f"{numeric(impact)} | {numeric(aggregate['gross_same_fills_return'], percent=True)} | "
                     f"{numeric(aggregate['net_total_return'], percent=True)} |")
    flipped, weak_gross = [], []
    for mode, result in results.items():
        stats = metrics(result, initial)
        if stats["gross_same_fills_return"] > 0 > stats["net_total_return"]:
            flipped.append(mode)
        elif stats["gross_same_fills_return"] < 0:
            weak_gross.append(mode)
    lines += ["", "全帳戶成本與報酬計入期末尚有持倉的已發生成交。毛報酬係加回同一批成交的成本，"
              "保留原成交與資金路徑。固定買賣價格相同時，原設定雙邊牌告手續費、一般證交稅及雙邊滑價合計約 "
              "0.785%，實際成本會隨成交價格、最低手續費與分批筆數變化。"]
    if flipped:
        lines.append(f"{'、'.join(flipped)} 的毛報酬為正，扣成本後轉負。")
    if weak_gross:
        lines.append(f"{'、'.join(weak_gross)} 的毛報酬已為負，成本進一步擴大虧損。")
    negative_years = []
    for year in range(2019, 2024):
        gross_by_mode = [sum((t.gross_pnl for t in closed_trades(result)
                              if t.exits[-1].session.year == year), ZERO) for result in results.values()]
        if all(value < 0 for value in gross_by_mode):
            negative_years.append(str(year))
    if negative_years:
        lines.append(f"{'、'.join(negative_years)} 年三個版本的完整部位毛損益同為負，成本進一步擴大該年虧損。")
    lines += ["", "## 出場原因與持有期間", "",
              "表中出場原因各列為「全部已成交賣出腿數／以此原因完成的整筆部位數」。"
              "V1 A、C 的固定停利歸入 TP2，C 僅在高於公司行動調整後初始停損的有效追蹤停損觸發時列為 Trailing。"
              "若觸發後跌停延後，保留原觸發原因。", "",
              "| 版本 | SL | TP1 | TP2 | Trailing | TimeExit | 其他 | 完整部位平均持有交易日 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    holding_by_reason = {}
    for mode, result in results.items():
        legs = Counter(decline_reason(t, f) for t in result.trades for f in t.exits)
        closed = closed_trades(result)
        terminal = Counter(decline_reason(t, t.exits[-1]) for t in closed)
        cells = " | ".join(f"{legs[reason]}/{terminal[reason]}" for reason in REASONS)
        lines.append(f"| {mode} | {cells} | {numeric(mean(t.sessions for t in closed))} |")
        holding_by_reason[mode] = defaultdict(list)
        for trade in closed:
            holding_by_reason[mode][decline_reason(trade, trade.exits[-1])].append(trade.sessions)
    lines += ["", "| 版本 | SL 平均持有日 | TP2 平均持有日 | Trailing 平均持有日 | TimeExit 平均持有日 |",
              "|---|---:|---:|---:|---:|"]
    for mode, groups in holding_by_reason.items():
        cells = " | ".join(numeric(mean(groups[r])) if groups[r] else "—"
                           for r in ("SL", "TP2", "Trailing", "TimeExit"))
        lines.append(f"| {mode} | {cells} |")
    total_labels = sum(label_counts.values())
    lines += ["", f"2,117 筆具完整輸入與淨損益的 V1 Meta-Labels 中，正標籤 "
              f"{label_counts[1]:,} 筆，比例 **{label_counts[1] / total_labels:.2%}**。"]
    text_report(path, lines)


def comparison_metrics(result, initial, *, benchmark=False):
    values = metrics(result, initial, benchmark=benchmark)
    win, loss = values["mean_win"], values["mean_loss"]
    trades = closed_trades(result)
    values["payoff_ratio"] = win / -loss if win is not None and loss is not None else None
    values["expectancy_r"] = mean(
        float(t.net_pnl / (t.risk_unit * t.entry.shares)) for t in trades
    ) if trades else None
    return values


def matched_rows(cfg, market, signals, policies):
    sessions = {day: i for i, day in enumerate(market.calendar)}
    for day, entries in sorted(signals.items()):
        for signal in sorted(entries, key=lambda item: item.symbol):
            if day < BACKTEST_START:
                continue
            key = f"{day}-{signal.symbol}"
            for mode, policy in policies.items():
                trade, refusal = potential_trade(cfg, market, signal, mode, sessions, END,
                                                  policy=policy, reference_lots=3)
                result = outcome(trade)
                yield dict(candidate_id=key, mode=mode,
                           status="complete" if result else "open_at_cutoff" if trade
                           else refusal or "no_following_session",
                           entry_time=trade.entry.executed_at if trade else None,
                           entry=trade.entry.price if trade else None,
                           shares=trade.entry.shares if trade else None,
                           risk_unit=trade.risk_unit if trade else None,
                           net_pnl=trade.net_pnl if result else None)


def matched_summary(rows):
    groups = defaultdict(dict)
    for row in rows:
        groups[row["candidate_id"]][row["mode"]] = row
    complete = []
    for modes in groups.values():
        keys = {(r["entry_time"], r["entry"], r["shares"], r["risk_unit"]) for r in modes.values()}
        if len(modes) != len(MODES) or len(keys) != 1:
            raise ValueError("Matched V2 variants must use identical entries")
        if all(r["status"] == "complete" for r in modes.values()):
            complete.append(modes)
    return dict(candidates=len(groups), matched_closed=len(complete),
                net_expectancy={m: float(mean(group[m]["net_pnl"] for group in complete)) if complete else None
                                for m in MODES})


def v2_record(trade, mode):
    state = trade.exit_state
    legs = split_lots(state.entry_lots) if mode == "B2" else (0, 0, state.entry_lots)
    row = trade_record(trade)
    row.update(unit_risk=trade.risk_unit, entry_lots=state.entry_lots,
               tp2_fraction=1 if mode == "A2" else dec(legs[1]) / state.entry_lots,
               runner_fraction=0 if mode == "A2" else dec(legs[2]) / state.entry_lots)
    return row


def sync_ledgers(output, results):
    from .analytics import TRADE_FIELDS

    fields = ("trade_id", "symbol", "session", "executed_at", "phase", "side", "shares", "price",
              "fee", "tax", "impact", "reason", "gross", "cost", "cash_change")
    for mode, result in results.items():
        folder = output / mode
        csv_file(folder / "trades.csv", (*TRADE_FIELDS, "unit_risk", "entry_lots", "runner_fraction"),
                 (v2_record(t, mode) for t in result.trades))
        csv_file(folder / "fills.csv", fields, map(fill_row, result.fills))
        csv_file(folder / "equity_curve.csv", AccountDay.__dataclass_fields__, map(asdict, result.equity))
        csv_file(folder / "events.csv", ("session", "symbol", "reason", "trade_id"), result.events)


def v2_report(path, summary, extra):
    lines = [
        "# Phase 1.8｜Momentum–VCP 開發期回測", "",
        f"44 檔固定快照 `{SNAPSHOT}`。回測 2019–2023，候選與標籤 2015–2023，2024 年起樣本外行情維持封存。",
        "A2、B2、C2 共用同一批 V2 訊號，全部以原有 TWSE 執行、原價成交、T+2、最小手續費、"
        "賣出稅 0.3% 與單邊滑價 10 bps 回放。起始資金 300 萬元，單檔上限 20%。"
        "V1 沿用已驗收的 0.5%／4 檔風險設定。V2 固定每筆 1.25%／7 檔，V1/V2 的差異包含資金配置。",
        "", "## 2019–2023 投組比較", "",
        "| 策略 | 平倉筆數 | 淨勝率 | 盈虧比 | 每筆淨期望（元） | 每筆淨期望（R） | PF | 成本（元） | 毛報酬 | 淨報酬 | 最大回撤 | Sharpe | Calmar | 平均曝險 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, row in summary.items():
        count = row["trade_count"]
        fields = (numeric(row["win_rate"], percent=True), numeric(row["payoff_ratio"]),
                  numeric(row["net_expectancy"]), numeric(row["expectancy_r"], 3),
                  numeric(row["profit_factor"]), numeric(row["total_cost"]),
                  numeric(row["gross_same_fills_return"], percent=True), numeric(row["net_total_return"], percent=True),
                  numeric(row["max_drawdown"], percent=True), numeric(row["sharpe"]),
                  numeric(row["calmar"]), numeric(row["mean_exposure"], percent=True))
        lines.append(f"| {mode} | {count if count is not None else '—'} | " + " | ".join(fields) + " |")
    lines += ["", "毛報酬加回同一批成交的成本。盈虧比為平均正淨損益除以平均負淨損益的絕對值。"
              "每筆 R 倍數以其原始成交股數與初始每股 R 為分母，再取平均。淨勝率以完整平倉的 trade_id 計算。"
              "實際資金與可用倉位會隨退出規則而變，另提供固定三張的配對候選結果。", "",
              "| 年度 | A2 淨報酬 | B2 淨報酬 | C2 淨報酬 |", "|---|---:|---:|---:|"]
    for year in range(2019, 2024):
        cells = [numeric(summary[f"V2 {m}"]["year_returns"][str(year)], percent=True) for m in MODES]
        lines.append(f"| {year} | " + " | ".join(cells) + " |")
    lot = extra["b2_lots"]
    fills = extra["b2_fills"]
    matched = extra["matched"]
    lines += ["", "## B2 分批與訊號時間", "",
              f"實際進場中，一張有 {lot['one']} 筆、兩張有 {lot['two']} 筆、至少三張有 {lot['three_plus']} 筆。"
              f"有實際 TP1 成交的部位 {fills['tp1']} 筆、有 TP2 成交的部位 {fills['tp2']} 筆。"
              f"一張採 C2；兩張在 2R 減一張、其餘續抱；三張以上每階減去向下取整的三分之一。"
              "兩次減倉後的剩餘部位沒有固定停利。", "",
              f"固定三張的開發驗證候選共 {matched['candidates']} 筆，三種出場均完成的同進場樣本 "
              f"{matched['matched_closed']} 筆。A2／B2／C2 的配對每筆淨期望分別為 "
              f"{'／'.join(numeric(matched['net_expectancy'][mode]) for mode in MODES)} 元。", "",
              "原停損與目標同日觸及，先走原停損。TP1 或 C2 追蹤門檻使保護價提高時立即生效。"
              "盤中觸發後，若同日低價也觸及新停損，在下一個停利腿前採取保守回落路徑。"
              "Chandelier 以進場後最高價減 3 倍當日 ATR14，只從次日生效。B2 進入剩餘部位階段後，"
              "收盤跌破 EMA20 會排程次日開盤退出。第 15 個交易日收盤漲幅不足 0.5R 的滯漲出場同樣排程次日。"
              "B2 已執行 TP1 時不再套用該次滯漲判斷。A2 最長持有 60 個交易日，B2/C2 最長 80 日。", "",
              "0.6% 為規格中的保護價加成。按本次牌告參數計算的同價名目來回成本約 0.785%，"
              "故此保護價仍可能實現小額淨虧損。ATR 與突破採每個截點已生效的除權息調整，交易價格維持原價。"
              "加權報酬指數收盤須高於 EMA60。個股收盤須高於 SMA50、SMA50 高於 SMA150，且 SMA150 高於 20 日前。"
              "突破須高於前 20 日高點，當日成交量須超過 20 日均量的 1.25 倍。"
              "RS 用當日流動、可交易集合的 60 個市場交易日相對報酬。"
              "取前 35% 時向上取整，同報酬依代號排序。VCP 使用 Wilder ATR、20 日布林帶寬（±2 倍母體標準差）"
              "與包含當日的 60 日線性分位數。保護低點用含當日的 11 個交易日。"
              "原始風險小於開盤價 3% 時不進場，1R 上限是開盤價的 8%。部位額度先預留每股 R 與 0.6% 成本墊，"
              "若按實際費率估計的原始停損總損失較高，採用較高估計。", "",
              "## V2 標籤與時間切割", "",
              f"全期共 {extra['signals']} 筆訊號，其中 {extra['unknown_institutional']} 筆的五日法人視窗不完整，"
              f"僅在其餘條件通過時保留。以 B2 固定三張走同一執行引擎，有 {extra['complete_labels']} 筆已完成且可標籤，"
              f"其中 {extra['usable_labels']} 筆也有完整的既有 20 日序列特徵。未成交及期末未平倉分別保留。",
              f"未完整候選原因為 {extra['incomplete_status_text']}。", "",
              "| 年 | 可用訓練樣本 | 可用驗證樣本 |", "|---|---:|---:|"]
    for row in extra["folds"]:
        lines.append(f"| {row['year']} | {row['train']} | {row['validation']} |")
    lines += ["", extra["training_note"], "",
              "相對強度排序的研究背景與 Chandelier 的定義分別來自動能文獻及指標文件。"
              "本輪數值均依任務規格固定，未在 2019–2023 反覆調參。"
              " [Jegadeesh 與 Titman](https://doi.org/10.1111/j.1540-6261.1993.tb04702.x)"
              " · [Minervini，交易型態與風險管理](https://www.mheducation.com/highered/mhp/product/trade-like-stock-market-wizard-how-achieve-super-performance-stocks-any-market.html)"
              " · [TA-Lib Chandelier Exit](https://ta-lib.org/functions/ce)"
              " · [TWSE 報酬指數編製要點](https://twse-regulation.twse.com.tw/TW/law/DOC01.aspx?FLCODE=FL047579&FLNO=4)"]
    text_report(path, lines)


def experiment(cfg, snapshot: Path, root: Path, archive: Path):
    cfg.check(START, END)
    market, manifest = read_snapshot(snapshot)
    if (manifest["snapshot"] != SNAPSHOT or manifest["quality"]["critical"] or len(market.symbols) != 44
            or dec(cfg.risk.initial_cash) != dec(3_000_000) or cfg.execution.lot_mode != "whole_lot"
            or (cfg.cost.slippage_bps, dec(cfg.cost.sell_tax_rate), dec(cfg.cost.commission_rate),
                cfg.cost.minimum_fee) != (10, dec("0.003"), dec("0.001425"), 20)):
        raise ValueError("Phase 1.8 requires the verified 44-stock snapshot and original whole-lot execution costs")
    labels = usable_v1_labels(archive)
    features = build_features(cfg, market)
    v1 = trend_pullback(cfg, market, features, manifest["universe"])
    baseline = {m: run(cfg, market, v1, m, start=BACKTEST_START, end=END) for m in V1_MODES}
    initial = dec(cfg.risk.initial_cash)
    original_metrics = json.loads((archive / "metrics.json").read_bytes())
    for mode, result in baseline.items():
        check_archive(archive / mode / "fills.csv", [fill_row(fill) for fill in result.fills])
        check_archive(archive / mode / "trades.csv", [trade_record(t) for t in result.trades])
        if metrics(result, initial) != original_metrics[mode]:
            raise ValueError(f"V1 portfolio metrics differ from the archived {mode} result")
    v1_diagnosis(root / "v1_diagnosis.md", baseline, labels, initial)

    v2_cfg = v2_portfolio(cfg)
    vcp = build_vcp_inputs(v2_cfg, market, manifest["universe"])
    policies = {m: MomentumExit(m, vcp.close_indicators) for m in MODES}
    results = {m: run(v2_cfg, market, vcp.signals, m, start=BACKTEST_START, end=END, policy=policy)
               for m, policy in policies.items()}
    candidates, sequences, outcomes = build_dataset(
        v2_cfg, market, features, vcp.signals, "B2", START, END, portfolio=results["B2"],
        policy=policies["B2"], reference_policy=policies["A2"], reference_lots=3,
    )
    folds = walk_forward(v2_cfg, market, candidates, outcomes)
    status = Counter(r["status"] for r in outcomes)
    ready = sum(c["has_features"] and r["label_end"] is not None
                for c, r in zip(candidates, outcomes, strict=True))
    comparisons = list(matched_rows(v2_cfg, market, vcp.signals, policies))
    sizing = Counter(t.exit_state.entry_lots for t in results["B2"].trades)
    summary = {"TAIEX 報酬指數": comparison_metrics(benchmark_result(market, BACKTEST_START, END, initial),
                                                    initial, benchmark=True)}
    summary.update({f"V1 {mode}": comparison_metrics(result, initial) for mode, result in baseline.items()})
    summary.update({f"V2 {mode}": comparison_metrics(result, initial) for mode, result in results.items()})
    fold_counts = [dict(year=f["year"], train=len(f["train"]), validation=len(f["validation"])) for f in folds]
    expand = ready < 1200 or any(row["validation"] < 150 for row in fold_counts)
    extra = dict(
        snapshot=SNAPSHOT,
        signals=len(candidates),
        unknown_institutional=vcp.institutional_unknown, complete_labels=status["complete"], usable_labels=ready,
        candidate_status=dict(status),
        incomplete_status_text="、".join(f"`{key}` {value} 筆" for key, value in sorted(status.items())
                                        if key != "complete") or "無",
        folds=fold_counts, matched=matched_summary(comparisons),
        b2_lots=dict(one=sizing[1], two=sizing[2], three_plus=sum(v for k, v in sizing.items() if k >= 3)),
        b2_fills={reason: sum(any(f.reason == reason for f in t.exits) for t in results["B2"].trades)
                  for reason in ("tp1", "tp2")},
        training_note=("目前 V2 樣本未達門檻。Phase 2 應先依點時資料把通過品質檢查的股票池擴至約 "
                       "120–150 檔，再按實際訊號密度重算各折。"
                       f"若僅按本輪平均密度作等比例估算，120–150 檔約有 {ready * 120 / 44:.0f}–"
                       f"{ready * 150 / 44:.0f} 筆可用標籤。此為容量估算，仍低於 1,200 筆門檻。"
                       if expand else "目前 V2 標籤數已達本輪規格的樣本門檻。"),
    )
    output = root / "v2"
    sync_ledgers(output, results)
    write_json(output / "metrics.json", summary)
    write_json(output / "experiment.json", extra)
    csv_file(output / "matched_entries.csv", ("candidate_id", "mode", "status", "entry_time", "entry",
                                              "shares", "risk_unit", "net_pnl"), comparisons)
    write_dataset(output / "dataset", v2_cfg, manifest, candidates, sequences, outcomes, folds,
                  excursion_summary(outcomes, v2_cfg.periods.initial_end), False)
    v2_report(root / "v2_backtest_report.md", summary, extra)
    return dict(snapshot=SNAPSHOT, labels=extra["usable_labels"], signals=extra["signals"],
                folds=fold_counts, b2_lots=extra["b2_lots"], b2_fills=extra["b2_fills"])
