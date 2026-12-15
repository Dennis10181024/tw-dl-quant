"""Phase 2 replay, benchmark definitions, and statistical audit."""

from collections import Counter
from dataclasses import asdict, replace
from datetime import date, datetime, time
from hashlib import sha256
from math import sqrt
from pathlib import Path
from types import SimpleNamespace
import json

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.stats import kurtosis, norm, skew

from ml_dataset.ranking_dataset import START, load_bundle
from models.rankers import MODEL_NAMES, MODEL_VERSION, daily_ranking, ranking_summary
from portfolio.topk_vol_managed import Rules, rebalance_indices, replay, volatility_target
from twquant.analytics import benchmark_result, metrics
from twquant.engine import AccountDay, Result, run
from twquant.market import ZERO, dec
from twquant.sources import write_json
from twquant.strategy import build_features, trend_pullback


END = date(2023, 12, 31)
COSTS = (10, 20, 30)
CONTROLS = 100
BLOCK = 20
BOOTSTRAPS = 2000
R1 = "R1"
NAMES = ("B0", "B1", "V1_A", R1, *MODEL_NAMES)


def with_slippage(cfg, basis_points):
    return replace(cfg, cost=SimpleNamespace(**(vars(cfg.cost) | {"slippage_bps": basis_points})))


def equal_weight_buy_hold(market, days, initial):
    """44 equally funded sleeves, fractional units, distributions held in cash."""
    sleeve = initial / len(market.symbols)
    unopened = set(market.symbols)
    shares, marks = {}, {}
    cash = initial
    turnover = {}
    curve = []
    for day in days:
        for symbol, units in list(shares.items()):
            key = day, symbol
            if action := market.actions.get(key):
                cash += units * action.cash_per_old
                if action.kind == "cash_merger":
                    del shares[symbol]
                    marks.pop(symbol)
                    continue
                shares[symbol] *= action.shares_per_old
                marks[symbol] = action.reference
            if bar := market.bars.get(key):
                marks[symbol] = bar.close
        # Use the first eligible close, like the published B0 normalization on day one.
        for symbol in sorted(unopened):
            bar = market.bars.get((day, symbol))
            if bar and market.is_tradable(day, symbol) and market.available(datetime.combine(day, time(21, 30)), symbol):
                cash -= sleeve
                shares[symbol] = sleeve / bar.close
                marks[symbol] = bar.close
                turnover[day] = turnover.get(day, ZERO) + sleeve
                unopened.remove(symbol)
        value = sum((marks[s] * units for s, units in shares.items()), ZERO)
        stale = sum(not market.is_tradable(day, s) for s in shares)
        curve.append(AccountDay(day, cash, value, ZERO, cash + value, stale))
    return Result(equity=curve), turnover, sorted(unopened)


def audit_metrics(result, initial, name, benchmark_notional=None):
    report = metrics(result, initial, benchmark=name in {"B0", "B1"})
    days = result.equity
    traded = dict(benchmark_notional or {})
    for fill in result.fills:
        if fill.side in {"buy", "sell"}:
            traded[fill.session] = traded.get(fill.session, ZERO) + fill.gross
    prior = [initial, *(row.equity for row in days[:-1])]
    report.update(annualized_turnover=sum(float(traded.get(row.session, ZERO) / base)
                                         for row, base in zip(days, prior, strict=True)) * 252 / len(days),
                  payoff=report["mean_win"] / -report["mean_loss"] if report["mean_win"] and report["mean_loss"] else None,
                  total_notional=float(sum(traded.values(), ZERO)))
    report["events"] = dict(Counter(row["reason"] for row in result.events))
    report["cost_breakdown"] = {kind: float(sum((getattr(f, kind) for f in result.fills), ZERO))
                                for kind in ("fee", "tax", "impact")}
    return report


def daily_returns(result, initial):
    curve = np.asarray([float(initial), *(float(row.equity) for row in result.equity)])
    return curve[1:] / curve[:-1] - 1


def bootstrap_indices(length, samples=BOOTSTRAPS, block=BLOCK):
    starts = np.random.default_rng(20231229).integers(length, size=(samples, (length + block - 1) // block))
    return ((starts[:, :, None] + np.arange(block)) % length).reshape(samples, -1)[:, :length]


def intervals(returns, taiex, buyhold, indices):
    sample = returns[indices]
    cumulative = np.expm1(np.log1p(sample).sum(axis=1))
    sd = sample.std(axis=1, ddof=1)
    sharpe = np.divide(sample.mean(axis=1) * sqrt(252), sd, out=np.full_like(sd, np.nan), where=sd > 0)

    def percentile(values):
        clean = values[np.isfinite(values)]
        return np.percentile(clean, [2.5, 97.5]).tolist() if len(clean) else [None, None]

    return dict(taiex=percentile(cumulative - taiex), buyhold=percentile(cumulative - buyhold),
                sharpe=percentile(sharpe))


def daily_sharpe(returns):
    sd = returns.std(ddof=1)
    return float(returns.mean() / sd) if sd else 0.0


def dsr_threshold(trials):
    n = len(trials)
    return float(np.std([daily_sharpe(r) for r in trials], ddof=1) * (
        (1 - np.euler_gamma) * norm.ppf(1 - 1 / n) + np.euler_gamma * norm.ppf(1 - 1 / (n * np.e))))


def deflated_sharpe(returns, threshold):
    sharpe = daily_sharpe(returns)
    variance = 1 - skew(returns, bias=False) * sharpe + (kurtosis(returns, fisher=False, bias=False) - 1) * sharpe**2 / 4
    return float(norm.cdf((sharpe - threshold) * sqrt((len(returns) - 1) / variance))) if variance > 0 else None


def _predictions(path, data, folds, meta, *, names=MODEL_NAMES, model_version=MODEL_VERSION):
    table = pq.ParquetFile(path).read()
    headers = table.schema.metadata or {}
    if headers.get(b"bundle_sha256") != meta["bundle_sha256"].encode() or headers.get(b"model_version") != model_version.encode():
        raise ValueError("Prediction file does not match the frozen data or model version")
    predictions = {name: {} for name in names}
    expected = {(date.fromisoformat(data["dates"][data["signal_index"][row]]),
                 str(data["symbols"][data["symbol_index"][row]])): fold["year"]
                for fold in folds for row in fold["predict"]}
    for row in table.to_pylist():
        key = row["signal_date"], row["symbol"]
        if expected.pop(key, None) != row["fold"] or not all(np.isfinite(row[n]) for n in names):
            raise ValueError(f"Invalid or duplicate OOF row {key}")
        for name in names:
            predictions[name].setdefault(key[0], {})[key[1]] = row[name]
    if expected:
        raise ValueError("OOF prediction rows are missing")
    return predictions


def _evidence(out, name, result, plans=()):
    target = out / name
    target.mkdir(parents=True, exist_ok=True)
    trades = [dict(trade_id=t.entry.trade_id, symbol=t.entry.symbol, opened=t.entry.session,
                   closed=t.exits[-1].session if not t.remaining and t.exits else None,
                   remaining=t.remaining, locked_shares=t.locked_shares, pending=t.pending,
                   costs=t.costs, gross_pnl=t.gross_pnl, net_pnl=t.net_pnl) for t in result.trades]
    for key, rows in (("equity", [asdict(x) for x in result.equity]), ("fills", [asdict(x) for x in result.fills]),
                      ("events", result.events), ("trades", trades), ("trade_plans", [asdict(x) for x in plans])):
        if rows:
            pq.write_table(pa.Table.from_pylist(rows), target / f"{key}.parquet")


def audit(cfg, market, panel, manifest, bundle, predictions_file, out, rules=Rules()):
    data, folds, meta = load_bundle(bundle)
    if rules.rebalance_days % meta["anchor_stride"]:
        raise ValueError("Replay schedule must use a multiple of the bundle's anchor stride")
    diagnostics_file = predictions_file.with_name("training_diagnostics.json")
    training = json.loads(diagnostics_file.read_bytes())
    if (training["bundle_sha256"] != meta["bundle_sha256"] or training["model_version"] != MODEL_VERSION
            or set(training["fold_curves"]) != {str(f["year"]) for f in folds}):
        raise ValueError("Training diagnostics do not describe this bundle and protocol")
    predictions = _predictions(predictions_file, data, folds, meta)
    initial = dec(cfg.risk.initial_cash)
    days = [day for day in market.calendar if START <= day <= END]
    schedule = rebalance_indices(panel.calendar, START, END, rules)
    baseline = benchmark_result(market, START, END, initial)
    equal_weight, sleeve_turnover, unopened = equal_weight_buy_hold(market, days, initial)
    base = {"B0": baseline, "B1": equal_weight}
    plans = {}
    main_metrics = {"B0": audit_metrics(baseline, initial, "B0"),
                    "B1": audit_metrics(equal_weight, initial, "B1", sleeve_turnover)}
    evidence = bundle / "replay"
    rule_scores = {panel.calendar[i]: {s: float(panel.momentum[i, j]) for j, s in enumerate(panel.symbols)
                                      if eligible[j]}
                   for i in schedule for eligible in [panel.eligible_features(i)]}
    random_scores = [
        {panel.calendar[i]: {s: float(value) for s, value in zip(rule_scores[panel.calendar[i]],
                                                               rng.random(len(rule_scores[panel.calendar[i]])), strict=True)}
         for i in schedule} for rng in map(np.random.default_rng, range(CONTROLS))
    ]
    score_maps = {R1: rule_scores, **predictions}
    sensitivity, random_paths = {}, {}
    signals = trend_pullback(cfg, market, build_features(cfg, market), manifest.get("universe"))
    for bps in COSTS:
        profile = with_slippage(cfg, bps)
        print(f"Replaying {bps} bps, four rankers and 100 random controls", flush=True)
        prior = run(profile, market, signals, "A", start=START, end=END)
        sensitivity[str(bps)] = {"B0": main_metrics["B0"]["net_total_return"],
                                 "B1": main_metrics["B1"]["net_total_return"],
                                 "V1_A": metrics(prior, initial)["net_total_return"]}
        if bps == 10:
            base["V1_A"] = prior
        for name, mapping in score_maps.items():
            version = "clenow90-pure-v1" if name == R1 else f"{MODEL_VERSION}/{name}"
            result, trade_plans = replay(profile, market, panel, mapping.__getitem__, version, START, END, rules)
            sensitivity[str(bps)][name] = float(result.equity[-1].equity / initial - 1)
            if bps == 10:
                base[name], plans[name] = result, trade_plans
        sample, paths = [], []
        for seed, scores in enumerate(random_scores):
            current, orders = replay(profile, market, panel, scores.__getitem__, f"random-uniform/{seed}", START, END, rules)
            sample.append(float(current.equity[-1].equity / initial - 1))
            if bps == 10:
                paths.append((current, orders))
        cutoffs = np.percentile(sample, [50, 95])
        sensitivity[str(bps)].update(zip(("Random p50", "Random p95"), cutoffs.tolist(), strict=True))
        random_paths[str(bps)] = sample
        if bps == 10:
            representative = {}
            for label, value in zip(("Random p50", "Random p95"), cutoffs, strict=True):
                seed = int(np.argmin(np.abs(np.asarray(sample) - value)))
                base[label], plans[label] = paths[seed]
                representative[label] = seed

    if abs(sensitivity["10"]["V1_A"] - (-0.2627306466666667)) > 1e-9:
        raise ValueError("V1_A does not reproduce the prior Phase 1.5 baseline")
    for name, result in base.items():
        if name not in main_metrics:
            main_metrics[name] = audit_metrics(result, initial, name)
        if name in plans:
            main_metrics[name]["plan_status"] = dict(Counter(p.status for p in plans[name]))
        _evidence(evidence, name.replace(" ", "_"), result, plans.get(name, ()))
    all_returns = {name: daily_returns(result, initial) for name, result in base.items()}
    blocks = bootstrap_indices(len(days))
    benchmark_bootstrap = [np.expm1(np.log1p(all_returns[name][blocks]).sum(axis=1)) for name in ("B0", "B1")]
    threshold = dsr_threshold([all_returns[name] for name in ("V1_A", R1, *MODEL_NAMES)])
    for name, row in main_metrics.items():
        net = row["net_total_return"]
        row["excess_taiex"] = net - main_metrics["B0"]["net_total_return"]
        row["excess_buyhold"] = net - main_metrics["B1"]["net_total_return"]
        row["bootstrap"] = intervals(all_returns[name], *benchmark_bootstrap, blocks)
        row["dsr"] = deflated_sharpe(all_returns[name], threshold)

    quality = {}
    for name in (R1, *MODEL_NAMES):
        all_daily, by_fold = [], {}
        for fold in folds:
            rows = np.asarray(fold["validation"])
            if name == R1:
                scores = data["clenow"][rows]
            else:
                scores = [predictions[name][date.fromisoformat(data["dates"][data["signal_index"][row]])][
                    data["symbols"][data["symbol_index"][row]]] for row in rows]
            daily = daily_ranking(data, rows, scores)
            by_fold[str(fold["year"])] = ranking_summary(daily)
            all_daily.extend(daily)
        quality[name] = dict(combined=ranking_summary(all_daily), folds=by_fold)
        write_json(evidence / f"{name}_ranking_daily.json", all_daily)

    protocol = dict(snapshot=manifest["snapshot"], synthetic=manifest["synthetic"], bundle=meta,
                    rules=asdict(rules), first_session=str(days[0]), last_session=str(days[-1]),
                    model_version=training["model_version"], versions=training["versions"],
                    training=training["training"], device=training["device"], gpu=training["gpu"],
                    deterministic=training["deterministic"],
                    prediction_sha256=sha256(predictions_file.read_bytes()).hexdigest(),
                    planned_rebalances=len(schedule), sigma_target=volatility_target(panel),
                    initial=float(initial), costs={k: getattr(cfg.cost, k) for k in ("commission_rate", "minimum_fee", "sell_tax_rate")},
                    folds=[{k: len(v) if isinstance(v, list) else v for k, v in f.items()} for f in folds],
                    bootstraps=BOOTSTRAPS, block=BLOCK, dsr_threshold_daily=threshold, dsr_trials=5,
                    random_controls=CONTROLS, random_representatives=representative, buyhold_unopened=unopened,
                    feature_only_rows=int((data["target_end_index"] < 0).sum()),
                    unavailable_label_rows=int(((data["target_end_index"] >= 0) & np.isnan(data["y_rank"])).sum()))
    output = dict(protocol=protocol, performance=main_metrics, ranking=quality, sensitivity=sensitivity,
                  random_returns=random_paths)
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "v2_ranking_metrics.json", output)
    write_report(out / "v2_ranking_report.md", output)
    return output


def write_report(path: Path, audit):
    p, m, q = (audit[key] for key in ("protocol", "performance", "ranking"))
    names = (*NAMES[:3], "Random p50", "Random p95", *NAMES[3:])

    def cell(value, fmt=".4f"):
        return "—" if value is None else format(value, fmt)

    def row(items):
        return "| " + " | ".join(map(str, items)) + " |"

    lines = ["# Phase 2 台股橫斷面排名與波動管理回測", "",
             f"實際交易日 {p['first_session']} 至 {p['last_session']}，初始資金 NT$ {p['initial']:,.0f}，"
             f"真實歷史快照 `{p['snapshot']}`。特徵與訓練資料限於 2015–2023，2024 年起保留區段未讀取。", "",
             f"B0 加權報酬指數為 **{m['B0']['net_total_return']:.4%}**，B1 44 檔等權買入持有為 **{m['B1']['net_total_return']:.4%}**。", ""]
    lines.extend([row(("策略", "毛報酬", "淨報酬", "CAGR", "超額 B0（pp）", "超額 B1（pp）", "勝 B0 / B1", "最大回撤", "Sharpe", "Sortino", "Calmar")),
                  row(("---",) + ("---:",) * 10)])
    for name in names:
        r = m[name]
        wins = " / ".join("是" if r[key] > 0 else "否" for key in ("excess_taiex", "excess_buyhold"))
        lines.append(row((name, *(cell(r[k], ".4%") for k in ("gross_same_fills_return", "net_total_return", "cagr")),
                          *(cell(100 * r[k], "+.4f") for k in ("excess_taiex", "excess_buyhold")), wins,
                          cell(r["max_drawdown"], ".4%"), *(cell(r[k]) for k in ("sharpe", "sortino", "calmar")))))
    lines.extend(["", row(("策略", "平均曝險", "年化雙邊周轉", "實付成本（NTD）", "完整平倉", "期末未平倉", "部位勝率", "盈虧比", "Profit Factor")),
                  row(("---",) + ("---:",) * 8)])
    for name in names:
        r = m[name]
        lines.append(row((name, cell(r["mean_exposure"], ".2%"), cell(r["annualized_turnover"], ".2%"),
                          cell(r["total_cost"], ",.2f"), cell(r["trade_count"], "d"), cell(r["open_trades"], "d"),
                          cell(r["win_rate"], ".2%"), cell(r["payoff"]), cell(r["profit_factor"]))))
    lines.extend(["", "## 逐年淨報酬", "", row(("策略", 2019, 2020, 2021, 2022, 2023)), row(("---",) + ("---:",) * 5)])
    lines.extend(row((name, *(cell(m[name]["year_returns"][str(year)], ".4%") for year in range(2019, 2024)))) for name in names)

    lines.extend(["", "## 排名品質", "", row(("策略", "驗證年", "日期數", "IC", "ICIR", "RankIC", "RankICIR", "Top 8 − Bottom 8")),
                  row(("---",) + ("---:",) * 7)])
    for name, quality in q.items():
        for fold, r in {"全部": quality["combined"], **quality["folds"]}.items():
            lines.append(row((name, fold, r["days"], *(cell(r[k]) for k in ("ic", "icir", "rank_ic", "rank_icir")), cell(r["spread"], ".4%"))))
    lines.extend(["", "## 成本敏感度與統計檢查", "", row(("策略", "10 bps 淨報酬", "20 bps 淨報酬", "30 bps 淨報酬")),
                  row(("---", "---:", "---:", "---:"))])
    lines.extend(row((name, *(cell(audit["sensitivity"][str(bps)][name], ".4%") for bps in COSTS))) for name in names)
    lines.extend(["", row(("策略", "超額 B0 的 95% CI", "超額 B1 的 95% CI", "Sharpe 的 95% CI", "DSR")), row(("---",) + ("---:",) * 4)])
    for name in names:
        r = m[name]
        cis = [" 至 ".join(cell(x, fmt) for x in r["bootstrap"][k]) for k, fmt in (("taiex", ".2%"), ("buyhold", ".2%"), ("sharpe", ".3f"))]
        lines.append(row((name, *cis, cell(r["dsr"], ".2%"))))
    beyond = [n for n in (R1, *MODEL_NAMES) if m[n]["excess_taiex"] > 0 and m[n]["excess_buyhold"] > 0]
    lines.extend(["", f"同時超過兩個基準的排名策略為 **{', '.join(beyond) if beyond else '無'}**。", "",
                  "## 回放口徑與限制", "",
                  f"- 排名策略每 {p['rules']['rebalance_days']} 個交易日於收盤後建單，共 {p['planned_rebalances']} 次。"
                  f"持有上限 {p['rules']['k']} 檔，名次跌出前 {p['rules']['exit_rank']}、跌破 SMA100 或無法交易才於再平衡退出。"
                  f"TAIEX 目標年化波動固定為 2015–2018 年第 75 百分位 **{p['sigma_target']:.4%}**。"
                  "波動係數以目標除以當日波動並限制在 0.25–1.0，指數在 SMA120 以下或相等時再乘 0.25。"
                  f"總曝險上限 95%，依 20 日波動倒數分配，單檔目標上限 {p['rules']['max_weight']:.0%}，"
                  f"既有部位的微調低於淨值 {p['rules']['trade_band']:.0%} 時略過。"
                  "每日收盤較進場後收盤高點回落超過 15% 或 4 倍 ATR20／收盤價兩者之較大值時，排定下次可成交的開盤全數退出。",
                  "- 已有保護性出場、賣單受限、三日買單逾期與整張取整皆可能使實際曝險偏離目標。"
                  "台股原價以整張成交，鎖漲跌停及停牌按既有規則處理，賣出款在 T+2 才可用於新買單。"
                  "減碼與新買單最多嘗試三個早盤，剛好可等到第一天賣單交割。完整退出單持續遞延，零股殘餘及期末未平倉留在淨值。",
                  "- 毛報酬以同一批成交的費用加回淨值計算。年化雙邊周轉把買賣原價成交金額各除以前一日淨值後平均，以 252 日年化。"
                  "Sharpe 和 Sortino 採零無風險利率。盈虧比和 Profit Factor 以完整持倉週期計，含沿用同一 trade_id 的加減碼。",
                  "- B0 用首日收盤歸一化。B1 在首個合資格收盤投入 1/44 本金的分數股，尚未具資格的份額留在現金。"
                  f"回放期間無合資格報價的名額（{', '.join(p['buyhold_unopened']) or '無'}）全期保留現金。"
                  "股票股利調整單位，現金股利、減資款與收購對價留在現金。"
                  "B1 是零摩擦研究基準，周轉欄只反映初始配置。兩個基準的平倉統計無適用值。V1_A 依同一歷史策略重跑並核對原報告淨報酬。",
                  f"- 隨機控制使用 100 個固定種子和相同規則。成本表是精確的樣本百分位。主表及信賴區間使用最接近百分位的實際路徑，"
                  f"p50 為種子 {p['random_representatives']['Random p50']}，p95 為種子 {p['random_representatives']['Random p95']}。",
                  f"- 信賴區間使用 {p['bootstraps']:,} 次循環移動區塊重抽樣，區塊長 {p['block']} 日，策略與基準使用同一組日期索引。"
                  "DSR 以日頻、報酬偏態及非超額峰態計算，試驗集合為 V1_A 和四個排名策略，"
                  "未涵蓋先前的參數探索，策略間也有相關性，故為開發期條件式診斷。"
                  " [Bailey 與 López de Prado](https://doi.org/10.2139/ssrn.2460551)",
                  "- RankIC 是逐日 Spearman，IC 是預測分數與 20 日超額報酬的 Pearson。ICIR 以逐日平均除以樣本標準差且未年化。"
                  "Top 8 − Bottom 8 是兩組的平均 20 日報酬差，未扣交易成本。預測可以使用無標籤日期，排名品質只使用標籤在驗證年內到期的日期。"
                  "5 日取樣的 20 日目標互相重疊，排名統計為描述性數字。",
                  "- TAIEX 的兩個 tabular 特徵當日全市場相同，橫斷面百分位皆為 0.5。市場資訊仍由序列通道及投組曝險規則使用。"
                  "法人缺值保存於資料包，LightGBM 按缺值處理，DL 在 fold 內標準化後以中性值輸入。",
                  "- R1 使用 90 日對數收盤價回歸，將日斜率轉成 252 日複利成長率後乘以 R²。"
                  "名次緩衝及波動係數採本實驗規格。 [Qlib 策略](https://github.com/microsoft/qlib/blob/main/docs/component/strategy.rst)"
                  " · [Moreira 與 Muir](https://www.nber.org/papers/w22208)",
                  "- 歷史候選池有 34 檔因來源品質排除，仍有樣本選擇偏差。日 K 資料無法驗證開盤深度、排隊優先與盤中成交，"
                  "資料缺口及公司行動的來源限制沿用 Phase 1.5 已記錄的審核範圍。 [查核資料](../verification/data_quality.md)",
                  "", "## 資料與模型版本", "",
                  f"`{p['model_version']}`，PyTorch {p['versions']['torch']}，LightGBM {p['versions']['lightgbm']}。"
                  f"本機訓練裝置 {p['gpu'] or p['device']}，種子 {', '.join(map(str, p['training']['seeds']))}，"
                  f"DL 固定 {p['training']['epochs']} epochs，LightGBM 固定 {p['training']['rounds']} boosting rounds。"
                  "PyTorch 使用確定性演算法，跨裝置或版本成果仍可能出現差異。", "",
                  f"資料包 {p['bundle']['rows']:,} 筆，含 {p['bundle']['labelled_rows']:,} 筆有效標籤，"
                  f"每 {p['bundle']['anchor_stride']} 個交易日採樣。另有 {p['feature_only_rows']} 筆超過期末而只有特徵，"
                  f"{p['unavailable_label_rows']} 筆因合資格開盤不足或無法取得標籤留空。"
                  f"資料包 SHA-256 `{p['bundle']['bundle_sha256']}`。"
                  f"OOF 預測 SHA-256 `{p['prediction_sha256']}`。", "",
                  row(("驗證年", "訓練列", "有標籤驗證列", "OOF 預測列")), row(("---", "---:", "---:", "---:"))])
    lines.extend(row((f["year"], f["train"], f["validation"], f["predict"])) for f in p["folds"])
    lines.extend(["", "逐筆計畫、成交、完整持倉與淨值在 `artifacts/ml_dataset/replay/`。統計全精度及每個隨機種子的報酬在 `v2_ranking_metrics.json`。", ""])
    path.write_text("\n".join(lines), encoding="utf-8-sig")
