"""Capital-matched Phase 2.5 replays and reviewable statistical evidence."""

from collections import Counter
from dataclasses import asdict, replace
from datetime import date, datetime, time
from hashlib import sha256
import json
from types import SimpleNamespace

import numpy as np

from ml_dataset.ranking_dataset import START, build_panel, load_bundle
from ml_dataset.ranking_dataset_v25 import load_bundle_v25
from models.rankers import V25_NAMES, V25_VERSION, daily_ranking, ranking_summary
from portfolio.ranking_audit import (
    BOOTSTRAPS, CONTROLS, COSTS, END, _evidence, _predictions, audit_metrics, bootstrap_indices,
    daily_returns, deflated_sharpe, dsr_threshold, equal_weight_buy_hold, intervals, with_slippage,
)
from portfolio.topk_vol_managed import Rules, V25_RULES, rebalance_indices, replay
from twquant.analytics import benchmark_result, csv_file
from twquant.market import dec
from twquant.sources import atomic, write_json


STRATEGIES = ("R2", *V25_NAMES, "ENS1_v25")
RANDOM_NAMES = ("Random_v25 p50", "Random_v25 p95")
PRIOR = "Phase2_ML1"
NAMES = ("B0", "B1", PRIOR, *RANDOM_NAMES, *STRATEGIES)
CAPITAL = {"A": 3_000_000, "B": 10_000_000}
BLOCK = 60
FOCAL = ("2330", "2454")


def render(path, lines):
    atomic(path, ("\n".join(lines).rstrip() + "\n").encode("utf-8-sig"))


def ranking_quality(data, folds, scores):
    quality = {}
    for name, mapping in scores.items():
        combined, yearly = [], {}
        for fold in folds:
            rows = np.asarray(fold["validation"])
            prediction = [mapping.get(date.fromisoformat(data["dates"][data["signal_index"][r]]), {}).get(
                data["symbols"][data["symbol_index"][r]], np.nan) for r in rows]
            daily = daily_ranking(data, rows, prediction)
            yearly[str(fold["year"])] = ranking_summary(daily)
            combined.extend(daily)
        quality[name] = dict(combined=ranking_summary(combined), folds=yearly)
    return quality


def classify_lots(market, observations, plans, lot):
    order_by_key = {(p.signal_date, p.symbol): p for p in plans if p.side == "buy"}
    for row in observations:
        session, symbol = row["planned_open"], row["symbol"]
        bar = market.bars.get((session, symbol))
        opening = float(bar.open) if bar else None
        available = (bar is not None and market.is_tradable(session, symbol)
                     and market.available(datetime.combine(session, bar.opening_time or time(9)), symbol)
                     and bar.open < bar.bounds(session)[1])
        plan = order_by_key.get((row["signal_date"], symbol))
        target = row["target_weight"]
        equity = row["signal_equity"]
        cap = equity * V25_RULES.max_weight
        one_lot = opening * lot if bar else None
        target_notional = equity * target if target is not None else None
        uncapped = equity * row["uncapped_weight"] if row["uncapped_weight"] is not None else None
        cap_block = bool(available and row["trend_eligible"] and not row["held_shares"] and one_lot > cap)
        selected_block = cap_block and target is not None
        effective_attempt = row["executable_buy_day"] == session
        only_cap = (selected_block and plan is not None and uncapped >= one_lot and effective_attempt
                    and row["buying_power_at_attempt"] >= row["one_lot_payable"]
                    and plan.executed_shares == 0)
        target_only = (available and not row["held_shares"] and target_notional is not None
                       and target_notional < one_lot <= cap)
        severe_cap = False
        if (available and row["trend_eligible"] and not row["held_shares"] and target is not None
                and abs(target_notional - cap) < 0.01 and effective_attempt and plan is not None):
            cap_lots, free_lots = int(cap // one_lot), int(uncapped // one_lot)
            severe_cap = (0 < cap_lots <= free_lots / 2 and plan.executed_shares == cap_lots * lot
                          and row["buying_power_at_attempt"] >= free_lots * row["one_lot_payable"])
        row.update(raw_open=opening, cap_notional=cap, tradable_open=bool(available), one_lot_notional=one_lot,
                   cap_block=cap_block, selected_cap_block=selected_block, cap_only=bool(only_cap),
                   target_weight_block=bool(target_only), cap_only_severe=bool(severe_cap),
                   buy_status=plan.status if plan else None, shares_bought=plan.executed_shares if plan else 0)


def lot_totals(rows):
    keys = ("cap_block", "selected_cap_block", "cap_only", "cap_only_severe", "target_weight_block")
    total = {key: sum(row[key] for row in rows) for key in keys}
    total["observations"] = len(rows)
    total["block_by_symbol"] = dict(Counter(row["symbol"] for row in rows if row["cap_block"]))
    total["focus"] = {s: dict(top8=sum(r["symbol"] == s for r in rows),
                              bought=sum(r["symbol"] == s and r["shares_bought"] > 0 for r in rows),
                              **{k: sum(r["symbol"] == s and r[k] for r in rows) for k in keys}) for s in FOCAL}
    return total


def _net(result, initial):
    return float(result.equity[-1].equity / initial - 1)


def _boot_cumulative(daily, blocks):
    return np.expm1(np.log1p(daily[blocks]).sum(axis=1))


def track(cfg, market, base_panel, panel, old_scores, scores, random, capital, evidence, *,
          start=START, end=END, schedule=None):
    cfg = replace(cfg, risk=SimpleNamespace(**(vars(cfg.risk) | {"initial_cash": capital})))
    initial = dec(capital)
    names = NAMES if old_scores is not None else tuple(name for name in NAMES if name != PRIOR)
    days = [day for day in market.calendar if start <= day <= end]
    b1, sleeve, unopened = equal_weight_buy_hold(market, days, initial)
    base = {"B0": benchmark_result(market, start, end, initial), "B1": b1}
    plans, sensitivity, samples, representative, observation = {}, {}, {}, {}, {}
    index = {day: i for i, day in enumerate(panel.calendar)}
    bull = np.array([panel.taiex[index[day]] > panel.taiex_sma200[index[day]] for day in days])
    for bps in COSTS:
        profile = with_slippage(cfg, bps)
        print(f"Track {capital:,} at {bps} bps, 5 Phase 2.5 strategies and {CONTROLS} controls", flush=True)
        case = {name: _net(result, initial) for name, result in base.items() if name in ("B0", "B1")}
        if old_scores is not None:
            prior, prior_plans = replay(profile, market, base_panel, old_scores.__getitem__, PRIOR, start, end, Rules())
            case[PRIOR] = _net(prior, initial)
            if bps == 10:
                base[PRIOR], plans[PRIOR] = prior, prior_plans
        for name, score in scores.items():
            records = [] if bps == 10 else None
            result, orders = replay(profile, market, panel, score.__getitem__, f"{V25_VERSION}/{name}", start, end,
                                    V25_RULES, lot_audit=records, schedule=schedule)
            case[name] = _net(result, initial)
            if records is not None:
                classify_lots(market, records, orders, cfg.risk.lot_size)
                base[name], plans[name], observation[name] = result, orders, records
        paths, returns = [], []
        for seed, score in enumerate(random):
            result, orders = replay(profile, market, panel, score.__getitem__, f"random-v25/{seed}", start, end,
                                    V25_RULES, schedule=schedule)
            returns.append(_net(result, initial))
            if bps == 10:
                paths.append((result, orders))
        case.update(zip(RANDOM_NAMES, np.percentile(returns, [50, 95]).tolist(), strict=True))
        if bps == 10:
            for name in RANDOM_NAMES:
                seed = int(np.argmin(np.abs(np.asarray(returns) - case[name])))
                representative[name] = seed
                base[name], plans[name] = paths[seed]
        sensitivity[str(bps)], samples[str(bps)] = case, returns

    days_returns = {name: daily_returns(result, initial) for name, result in base.items()}
    blocks = bootstrap_indices(len(days), block=BLOCK)
    bootstrap_bench = [_boot_cumulative(days_returns[name], blocks) for name in ("B0", "B1", RANDOM_NAMES[0])]
    threshold = dsr_threshold([days_returns[name] for name in names if name in (PRIOR, *STRATEGIES)])
    performance = {}
    for name in names:
        result = base[name]
        row = audit_metrics(result, initial, name, sleeve if name == "B1" else None)
        exposure = np.array([float(day.market_value / day.equity) for day in result.equity])
        row.update(bull_days=int(bull.sum()), bull_mean_exposure=float(exposure[bull].mean()),
                   bull_days_exposure_above_80=int(np.count_nonzero(bull & (exposure > 0.80))))
        net = row["net_total_return"]
        row.update(excess_b0=net - sensitivity["10"]["B0"],
                   excess_b1=net - sensitivity["10"]["B1"],
                   excess_random=net - sensitivity["10"][RANDOM_NAMES[0]],
                   dsr=deflated_sharpe(days_returns[name], threshold))
        bootstrap = intervals(days_returns[name], *bootstrap_bench[:2], blocks)
        cumulative = _boot_cumulative(days_returns[name], blocks)
        bootstrap.update(net=np.percentile(cumulative, [2.5, 97.5]).tolist(),
                         random_p50=np.percentile(cumulative - bootstrap_bench[2], [2.5, 97.5]).tolist())
        row["bootstrap"] = bootstrap
        if name in plans:
            row["plan_status"] = dict(Counter(p.status for p in plans[name]))
        performance[name] = row
        _evidence(evidence, name.replace(" ", "_"), result, plans.get(name, ()))
    fields = tuple(observation[STRATEGIES[0]][0])
    csv_file(evidence / "lot_observations.csv", ("strategy", *fields),
             (dict(strategy=name, **row) for name, records in observation.items() for row in records))
    lot = {name: lot_totals(records) for name, records in observation.items()}
    lot["all"] = lot_totals([row for records in observation.values() for row in records])
    return dict(capital=capital, performance=performance, sensitivity=sensitivity, random_returns=samples,
                random_representatives=representative, lot_audit=lot, buyhold_unopened=unopened,
                dsr_threshold_daily=threshold)


def percent(value):
    return "—" if value is None else f"{value:.4%}"


def number(value):
    return "—" if value is None else f"{value:.4f}"


def ci(bounds, fn=percent):
    return f"{fn(bounds[0])} 至 {fn(bounds[1])}"


def add_table(lines, headers, rows):
    lines.extend(("| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"))
    lines.extend("| " + " | ".join(map(str, row)) + " |" for row in rows)
    lines.append("")


def write_report_v25(path, result):
    p = result["protocol"]
    meta = p["bundle"]
    lines = ["# Phase 2.5｜60 日排名與低周轉回測", "",
             f"44 檔實際資料快照 `{meta['snapshot']}`。回放 {p['first_session']} 至 {p['last_session']}。"
             "2024 年起行情、特徵、標籤及訓練資料維持封存。", "",
             f"同一套原價整張、T+2、最低手續費 20 元、賣出稅 0.3%。"
             f"每 40 個市場交易日收盤再平衡（{p['rebalances']} 次），開盤起最多試三日的買賣調整可等候交割。"
             "固定 K=8、緩衝 18 名、5% 調整門檻、0.5 分數 EMA。EMA 僅用本次及上次再平衡的可用分數。", "",
             "多頭目標 95%，TAIEX 年波動超過 28% 才降低，多頭折減最低 0.55。"
             "TAIEX 不高於 SMA200 時，再平衡毛曝險目標 30%。SMA120 與名次緩衝決定全出，"
             "再平衡可按權重減碼。每日收盤以歷史持倉最高收盤減去 max(18%, 4.5×ATR20/收盤) 的百分比排程退出。"
             "實際曝險受整張、現金交割、漲跌停、權重門檻與合資格股數影響。", ""]
    for track_name, t in result["tracks"].items():
        portfolio = t["performance"]
        lines += [f"## Track {track_name}｜NT$ {t['capital']:,} 整張", ""]
        add_table(lines, ("策略", "毛報酬", "淨報酬", "CAGR", "超額 B0", "超額 B1", "超額隨機 p50",
                          "MDD", "Sharpe", "Sortino", "Calmar"),
                  ((name, *(percent(row[key]) for key in (
                      "gross_same_fills_return", "net_total_return", "cagr", "excess_b0", "excess_b1", "excess_random",
                      "max_drawdown")), *(number(row[key]) for key in ("sharpe", "sortino", "calmar")))
                   for name in NAMES for row in (portfolio[name],)))
        add_table(lines, ("策略", "平均曝險", "多頭日平均曝險", "多頭日曝險 >80% 天數",
                          "年化雙邊周轉", "總成本 NTD", "2019", "2020", "2021", "2022", "2023"),
                  ((name, percent(row["mean_exposure"]), percent(row["bull_mean_exposure"]),
                    f"{row['bull_days_exposure_above_80']}/{row['bull_days']}", percent(row["annualized_turnover"]),
                    f"{row['total_cost']:,.2f}", *(percent(row["year_returns"][str(y)]) for y in range(2019, 2024)))
                   for name in NAMES for row in (portfolio[name],)))
        add_table(lines, ("策略", "10 bps", "20 bps", "30 bps", "淨報酬 95% CI", "超額 B0 95% CI",
                          "超額 B1 95% CI", "超額隨機 p50 95% CI", "Sharpe 95% CI", "DSR"),
                  ((name, *(percent(t["sensitivity"][str(bps)][name]) for bps in COSTS),
                    *(ci(row["bootstrap"][k]) for k in ("net", "taiex", "buyhold", "random_p50")),
                    ci(row["bootstrap"]["sharpe"], number), percent(row["dsr"]))
                   for name in NAMES for row in (portfolio[name],)))
        reps = ", ".join(f"{name} seed {seed}" for name, seed in t["random_representatives"].items())
        lines += [f"隨機控制主表採最接近分位的實際路徑（{reps}），成本敏感度表採 100 條路徑的精確樣本分位。"
                  "超額報酬欄以精確 p50 為基準，重抽樣區間以 p50 代表路徑配對。", ""]
    lines += ["## 60 日排名品質", "",
              "60 日標籤用 t+1 至 t+61 的可交易原價開盤在因果還原尺度上計算。"
              "每折只用同年內到期的驗證標籤，年末仍可做特徵預測。訓練終點在驗證起點之前，另隔 60 個 TWSE 交易日。"
              "序列維持 20×12。市場欄位依訓練日期去重後在各折標準化。營收排名有缺值時，"
              "R2 的營收分量給 0.5。DL 使用訓練標準化及五個觀測遮罩。", "",
              "模型分數與資金規模無關。B0／B1 無股票排名。隨機排名品質只含有標籤的再平衡錨點。"
              "Top8−Bottom8 為扣成本前 60 日超額報酬差，5 日標籤有重疊。", ""]
    add_table(lines, ("策略", "觀測日", "IC", "RankIC", "ICIR", "RankICIR", "Top8−Bottom8"),
              ((name, q["days"], *(number(q[k]) for k in ("ic", "rank_ic", "icir", "rank_icir")), percent(q["spread"]))
               for name, comparisons in result["ranking"].items() for q in (comparisons["combined"],)))
    add_table(lines, ("驗證年", "訓練列", "有效驗證列", "特徵預測列"),
              ((row["year"], row["train"], row["validation"], row["predict"]) for row in p["folds"]))
    lines += ["## 可重現設定", "",
              f"{meta['rows']:,} 列，{meta['labelled_rows']:,} 筆可用標籤。種子 "
              f"{', '.join(map(str, p['training']['seeds']))}，固定 {p['training']['epochs']} epochs 與 "
              f"{p['training']['rounds']} boosting rounds。本機 PyTorch {p['versions']['torch']}，"
              f"LightGBM {p['versions']['lightgbm']}，{p['gpu']}。TCN {p['parameters']['DL1_v25']:,} 個參數。", "",
              f"資料 SHA-256 `{meta['bundle_sha256']}`，OOF 預測 SHA-256 `{p['predictions_sha256']}`。", "",
              "Phase2_ML1 使用原始 OOF 分數與 Phase 2 規則獨立按兩種本金回放。Track A 以封存 Phase 2 "
              "淨報酬驗證一致。B0 為加權報酬指數，B1 為等權零摩擦買持。毛報酬加回原始成交成本。"
              "超額是累積報酬相減，年化周轉為買加賣。資料品質、適用的交易日與公司行動仍受原快照限制。", "",
              "採 2,000 次循環移動區塊重抽樣，區塊 60 個交易日，各路徑用相同的日期索引。"
              "DSR 以 Phase2_ML1 加上五個 Phase 2.5 方法共 6 個相關試驗估計，未涵蓋先前探索。"
              "開發期結果無法驗證樣本外優勢。 [DSR 研究](https://doi.org/10.2139/ssrn.2460551)", "",
              "逐日淨值、成交、委託及高價整張逐筆稽核可在本機 `artifacts/ml_dataset/replay_v25/` 查閱。"
              "完整統計及 100 個亂數種子的淨報酬見同目錄的指標 JSON。"
              " [高價整張稽核](v25_lot_audit.md) · [營收資料驗收](../verification/revenue_data_quality.md)"]
    render(path, lines)


def write_lot_audit(path, tracks):
    lines = ["# Phase 2.5｜高價股整張稽核", "",
             "母數是五個 Phase 2.5 策略各自再平衡日的 EMA Top 8 觀測，"
             "同一股票可出現在多個策略和日期。用下一個交易日原價開盤對照訊號日淨值設定的 20% 上限。"
             "漲停、停牌、未通過 SMA120 或已持有的股票排除在單張超上限的事件之外。", "",
             "『超上限且入選』限有目標權重的部位。『僅受硬上限』還要求首日實際嘗試買進、"
             "當時購買力可付一張、去除權重上限後同一配置的逆波動目標可付一張，且最終未買到。"
             "『硬上限減半』要求實際買到上限允許的張數，卻至多為解除硬上限後張數的一半，"
             "且實際嘗試時購買力足以支付後者。『低於目標一張』指一張在 20% 以下，但超過該檔目標配置。", ""]
    columns = ("observations", "cap_block", "selected_cap_block", "cap_only", "cap_only_severe", "target_weight_block")
    for name, t in tracks.items():
        lot = t["lot_audit"]
        lines += [f"## Track {name}｜NT$ {t['capital']:,}", ""]
        add_table(lines, ("策略", "Top 8 觀測", "單張超上限", "超上限且入選", "僅受硬上限", "硬上限減半", "低於目標一張"),
                  ((s, *(lot[s][key] for key in columns)) for s in (*STRATEGIES, "all")))
        add_table(lines, ("代號", "Top 8 次數", "單張超上限", "超上限且入選", "僅受硬上限",
                          "硬上限減半", "低於目標一張", "有買進"),
                  ((s, *(lot["all"]["focus"][s][key] for key in
                         ("top8", "cap_block", "selected_cap_block", "cap_only", "cap_only_severe",
                          "target_weight_block", "bought")))
                   for s in FOCAL))
        blocked = "、".join(f"{s} {n} 次" for s, n in sorted(lot["all"]["block_by_symbol"].items()))
        lines += [f"超上限事件分布為 {blocked or '無'}。", ""]
    render(path, lines)


def audit_v25(cfg, market, panel, bundle, out, coverage):
    data, folds, meta = load_bundle_v25(bundle)
    if coverage["sources"] != meta["revenue"]["sources"]:
        raise ValueError("Revenue cache differs from the training bundle")
    path = bundle / "v25_oof_rank_predictions.parquet"
    training = json.loads((bundle / "v25_training_diagnostics.json").read_bytes())
    if (training["bundle_sha256"] != meta["bundle_sha256"] or training["model_version"] != V25_VERSION
            or set(training["fold_curves"]) != {str(f["year"]) for f in folds}):
        raise ValueError("Training audit does not match the Phase 2.5 bundle")
    scores = _predictions(path, data, folds, meta, names=STRATEGIES, model_version=V25_VERSION)
    old_data, old_folds, old_meta = load_bundle(bundle)
    old_scores = _predictions(bundle / "oof_rank_predictions.parquet", old_data, old_folds, old_meta)["ML1"]
    schedule = rebalance_indices(panel.calendar, START, END, V25_RULES)
    universe = {panel.calendar[i]: tuple(sorted(scores["R2"][panel.calendar[i]])) for i in schedule}
    random = [{day: dict(zip(symbols, rng.random(len(symbols)), strict=True)) for day, symbols in universe.items()}
              for rng in map(np.random.default_rng, range(CONTROLS))]
    base_panel = build_panel(cfg, market)
    tracks = {name: track(cfg, market, base_panel, panel, old_scores, scores, random, capital,
                          bundle / "replay_v25" / name) for name, capital in CAPITAL.items()}
    archived = json.loads((out / "v2_ranking_metrics.json").read_bytes())["performance"]["ML1"]["net_total_return"]
    if abs(tracks["A"]["sensitivity"]["10"][PRIOR] - archived) > 1e-12:
        raise ValueError("Track A does not reproduce the archived Phase 2 ML1 baseline")
    ranking_maps = {PRIOR: old_scores, **scores}
    for name, values in tracks.items():
        for kind, seed in values["random_representatives"].items():
            ranking_maps[f"{kind} Track {name}"] = random[seed]
    protocol = dict(bundle=meta, rules=asdict(V25_RULES), rebalances=len(schedule),
                    first_session=str(panel.calendar[schedule[0]]), last_session=str(panel.calendar[-1]),
                    folds=[{k: len(v) if isinstance(v, list) else v for k, v in fold.items()} for fold in folds],
                    predictions_sha256=sha256(path.read_bytes()).hexdigest(), model_version=V25_VERSION,
                    training=training["training"], versions=training["versions"], parameters=training["parameters"],
                    preprocessing=training["preprocessing"], deterministic=training["deterministic"],
                    device=training["device"], gpu=training["gpu"], random_controls=CONTROLS,
                    block=BLOCK, bootstraps=BOOTSTRAPS, dsr_trials=6)
    result = dict(protocol=protocol, tracks=tracks, ranking=ranking_quality(data, folds, ranking_maps))
    write_json(out / "v25_ranking_metrics.json", result)
    write_report_v25(out / "v25_ranking_report.md", result)
    write_lot_audit(out / "v25_lot_audit.md", tracks)
    return result
