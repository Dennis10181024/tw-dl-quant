"""One-shot evaluation and immutable GRU checkpoint publishing."""

from datetime import date, datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree

import numpy as np
import torch

from ml_dataset.ranking_dataset import START as DEVELOPMENT_REPLAY_START
from ml_dataset.ranking_dataset_v25 import build_dataset_v25, build_panel_v25, load_bundle_v25, walk_forward_v25
from models.rankers import V25_VERSION, train_bundle
from oos.collect import PROTOCOL, START
from oos.data import file_hash
from oos.window import evaluation_config
from portfolio.ranking_audit import _predictions
from portfolio.ranking_audit_v25 import (
    CAPITAL, COSTS, RANDOM_NAMES, STRATEGIES, add_table, ci, number, percent, ranking_quality, render, track,
)
from portfolio.topk_vol_managed import V25_RULES, rebalance_indices
from twquant.sources import write_json


FROZEN = "f43dae177b1841e47f9d02a90d3b6fc13e9388df"
PRIMARY = "DL2_v25"
REPORT = Path("artifacts/oos/final_oos_report.md")
METRICS = REPORT.with_name("final_oos_metrics.json")
PRODUCTION = Path("artifacts/models/prod_dl2_gru_v25")
DEVELOPMENT_BUNDLE = Path("artifacts/ml_dataset")
YEARS = range(2024, 2027)
CORE = (
    "configs/phase1.toml", "src/oos/data.py", "src/oos/window.py", "src/oos/evaluation.py",
    "src/twquant/engine.py", "src/twquant/settlement.py", "src/ml_dataset/ranking_dataset.py",
    "src/ml_dataset/ranking_dataset_v25.py", "src/models/rankers.py", "src/portfolio/topk_vol_managed.py",
    "src/portfolio/ranking_audit_v25.py",
)


def schedule_oos(calendar, end):
    return tuple(i for i in rebalance_indices(calendar, DEVELOPMENT_REPLAY_START, end, V25_RULES)
                 if calendar[i] >= START)


def register_run(folder, evidence):
    sources = {name: file_hash(Path(name)) for name in CORE}
    identity = dict(frozen=FROZEN, protocol=file_hash(PROTOCOL), sources=sources,
                    snapshot=evidence["input_hashes"], data_end=evidence["last_session"])
    fingerprint = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    journal = folder / "one_shot.json"
    registered = identity | {"fingerprint": fingerprint}
    if journal.exists():
        if json.loads(journal.read_bytes()) != registered:
            raise ValueError("One-shot run is registered for a different dataset or strategy code")
    else:
        with journal.open("x", encoding="utf-8") as out:
            json.dump(registered, out, indent=2, sort_keys=True)
    return registered


def audit_frozen_prefix(data):
    dev, _, _ = load_bundle_v25(DEVELOPMENT_BUNDLE)
    stop = len(dev["y_rank"])
    for name in ("signal_index", "symbol_index", "X_tab", "X_seq", "r2"):
        np.testing.assert_array_equal(dev[name], data[name][:stop], err_msg=f"frozen 2015–2023 {name}")


def publish_checkpoint(temp, output, data, fold, run_id):
    seeds = {f"seed_{seed}.pt": file_hash(temp / f"seed_{seed}.pt") for seed in (17, 41, 73)}
    combined = sha256(json.dumps(seeds, sort_keys=True).encode()).hexdigest()
    analysis = dict(version_id=f"DL2_v25-{fold['year']}-{combined[:12]}", model_type=PRIMARY, git_commit=FROZEN,
                    created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    notes="Frozen Phase 2.5 GRU three-seed average. Paper trading only.",
                    weights_sha256=combined, individual_weights=seeds, scaler_sha256=file_hash(temp / "scaler.json"),
                    prediction_year=fold["year"], train_label_end=str(data["dates"][
                        data["target_end_index"][fold["train"]].max()]), experiment=run_id,
                    width=json.loads((temp / "scaler.json").read_bytes())["dl_width"])
    if output.is_dir():
        existing = json.loads((output / "manifest.json").read_bytes())
        if any(existing[key] != analysis[key] for key in analysis if key != "created_at"):
            raise ValueError("The existing production checkpoint is immutable")
        return existing
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(temp / "manifest.json", analysis)
    copytree(temp, output)
    return analysis


def load_checkpoint(folder):
    info = json.loads((folder / "manifest.json").read_bytes())
    weights = {name: file_hash(folder / name) for name in info["individual_weights"]}
    if (info["git_commit"] != FROZEN or info["model_type"] != PRIMARY or weights != info["individual_weights"]
            or set(weights) != {f"seed_{seed}.pt" for seed in (17, 41, 73)}
            or sha256(json.dumps(weights, sort_keys=True).encode()).hexdigest() != info["weights_sha256"]
            or file_hash(folder / "scaler.json") != info["scaler_sha256"]):
        raise ValueError("Paper checkpoint hash or frozen model provenance differs")
    return info


def inference(panel, i, checkpoint=PRODUCTION):
    from models.rankers import GRURankerNet, apply_tabular_v25

    info = load_checkpoint(checkpoint)
    scaler = json.loads((checkpoint / "scaler.json").read_bytes())
    eligible = panel.eligible_features(i)
    seq, tab = panel.features(i, eligible)
    if not np.any(eligible):
        return {}
    _, tab = apply_tabular_v25(tab, scaler)
    seq = np.nan_to_num((seq - np.asarray(scaler["seq_mean"])) / scaler["seq_std"], nan=0.0).clip(-12, 12)
    inputs = tuple(torch.as_tensor(a, dtype=torch.float32) for a in (seq, tab))
    predictions = []
    with torch.inference_mode():
        for file in info["individual_weights"]:
            model = GRURankerNet(tabular=info["width"]).eval()
            model.load_state_dict(torch.load(checkpoint / file, map_location="cpu", weights_only=True))
            predictions.append(model(*inputs).numpy())
    return dict(zip(np.asarray(panel.symbols)[eligible].tolist(), np.mean(predictions, axis=0).tolist(), strict=True))


def write_blocked(evidence):
    result = dict(status="blocked", primary=PRIMARY, frozen=FROZEN,
                  cutoff=evidence["requested_end"], blockers=evidence["quality"]["critical"],
                  primary_hypothesis_pass=False, real_money="NO-GO")
    if METRICS.is_file() and json.loads(METRICS.read_bytes()).get("status") == "complete":
        raise ValueError("A completed one-shot result is immutable")
    write_json(METRICS, result)
    render(REPORT, ["# Phase 3｜最終樣本外評估", "",
                    "正式回測停在資料品質閘門。未計算樣本外策略績效、未形成 OOS 結論。",
                    f"主模型為 {PRIMARY}。目前實盤判定 **No-Go（未驗證）**。", "",
                    f"尚有 {len(result['blockers'])} 項品質阻擋。 [逐項資料驗收](oos_data_quality.md)"])
    return result


def _replay_all(cfg, market, panel, data, folds, meta, train_path, folder):
    path = train_path / "v25_oof_rank_predictions.parquet"
    scores = _predictions(path, data, folds, meta, names=STRATEGIES, model_version=V25_VERSION)
    end = market.calendar[-1]
    schedule = schedule_oos(market.calendar, end)
    universe = {market.calendar[i]: tuple(sorted(scores["R2"][market.calendar[i]])) for i in schedule}
    random = [{d: dict(zip(s, rng.random(len(s)), strict=True)) for d, s in universe.items()}
              for rng in map(np.random.default_rng, range(100))]
    tracks = {name: track(cfg, market, None, panel, None, scores, random, capital, folder / "replay" / name,
                          start=START, end=end, schedule=schedule) for name, capital in CAPITAL.items()}
    return tracks, ranking_quality(data, folds, scores), len(schedule)


def evaluate(cfg, market, revenue, evidence, folder):
    if market is None or evidence["quality"]["critical"]:
        return write_blocked(evidence)
    registered = register_run(folder, evidence)
    if METRICS.is_file():
        old = json.loads(METRICS.read_bytes())
        if old.get("status") == "complete":
            if old["registration"] != registered:
                raise ValueError("Existing one-shot report has different provenance")
            render_report(old)
            return old
    lock = folder / "evaluation.running"
    with lock.open("x") as handle:
        handle.write(registered["fingerprint"])
    try:
        return evaluate_registered(cfg, market, revenue, registered, folder)
    finally:
        lock.unlink()


def evaluate_registered(cfg, market, revenue, registered, folder):
    end = market.calendar[-1]
    cfg = evaluation_config(cfg, end)
    panel = build_panel_v25(cfg, market, revenue)
    arrays = folder / "oos_rank_arrays.npz"
    if arrays.is_file():
        with np.load(arrays, allow_pickle=False) as handle:
            data = dict(handle)
        folds = walk_forward_v25(market.calendar, data["signal_index"], data["target_end_index"],
                                 data["y_rank_60d"], years=YEARS)
    else:
        data, folds = build_dataset_v25(cfg, market, panel, years=YEARS)
        np.savez_compressed(arrays, **data)
    audit_frozen_prefix(data)
    data["y_rank"] = data["y_rank_60d"]
    meta = dict(bundle_sha256=file_hash(arrays))
    train_path, weights_path = folder / "training", folder / "checkpoint_staging"
    diagnostic = train_path / "v25_training_diagnostics.json"
    if not diagnostic.is_file():
        train_bundle(DEVELOPMENT_BUNDLE, train_path, "cuda", phase25=True, prepared=(data, folds, meta),
                     primary_checkpoint=weights_path)
    training = json.loads(diagnostic.read_bytes())
    if training["bundle_sha256"] != meta["bundle_sha256"] or training["model_version"] != V25_VERSION:
        raise ValueError("Saved OOS training run does not match its inputs")
    tracks, ranking, cadence = _replay_all(cfg, market, panel, data, folds, meta, train_path, folder)
    passes = {}
    for name, track_result in tracks.items():
        model = track_result["performance"][PRIMARY]
        passes[name] = bool(model["excess_b0"] > 0 and model["excess_b1"] > 0 and model["excess_random"] > 0
                            and model["bootstrap"]["random_p50"][0] > 0)
    model = publish_checkpoint(weights_path, PRODUCTION, data, folds[-1], registered["fingerprint"])
    report = dict(status="complete", primary=PRIMARY, registration=registered, track_pass=passes,
                  primary_hypothesis_pass=all(passes.values()), real_money="NO-GO (paper-only mandate)",
                  start=str(next(d for d in market.calendar if d >= START)), end=str(end), rebalances=cadence,
                  ranking=ranking, tracks=tracks, checkpoint=model, dataset=meta,
                  folds=[{k: len(v) if isinstance(v, list) else v for k, v in fold.items()} for fold in folds])
    render_report(report)
    write_json(METRICS, report)
    print(f"One-shot report saved to {REPORT}", flush=True)
    return report


def render_report(report):
    lines = ["# Phase 3｜最終樣本外評估", "",
             f"真實行情期間 {report['start']} 至 {report['end']}。固定 44 檔，{report['rebalances']} 次收盤再平衡。"
             "原價整張，T+2，賣出稅 0.3%，主要滑價單邊 10 bps。", "",
             f"預先登記主模型 **{PRIMARY}**。雙軌研究門檻結果 **"
             f"{'通過' if report['primary_hypothesis_pass'] else '未通過'}**，實盤 **No-Go**。", "",
             "研究門檻要求兩軌淨報酬高於 B0、B1、隨機 p50，並且相對隨機 p50 的 95% 配對區間下界為正。"
             "其他模型僅為固定對照。本系統只執行紙上交易。 [預先登記](preregistered_protocol.md)", ""]
    for label, track_data in report["tracks"].items():
        rows = track_data["performance"]
        lines += [f"## Track {label}｜NT$ {track_data['capital']:,}", ""]
        add_table(lines, ("策略", "毛報酬", "淨報酬", "CAGR", "超額 B0", "超額 B1", "超額隨機 p50", "MDD",
                          "Sharpe", "Sortino", "Calmar"),
                  ((n, *(percent(r[k]) for k in ("gross_same_fills_return", "net_total_return", "cagr", "excess_b0",
                                                 "excess_b1", "excess_random", "max_drawdown")),
                    *(number(r[k]) for k in ("sharpe", "sortino", "calmar"))) for n, r in rows.items()))
        add_table(lines, ("策略", "平均曝險", "年化雙邊周轉", "成本 NTD", "完整平倉", "部位勝率", "盈虧比", "PF",
                          "2024", "2025", "2026 YTD"),
                  ((n, percent(r["mean_exposure"]), percent(r["annualized_turnover"]), f"{r['total_cost']:,.2f}",
                    r["trade_count"] if r["trade_count"] is not None else "—", percent(r["win_rate"]),
                    number(r["payoff"]), number(r["profit_factor"]),
                    *(percent(r["year_returns"].get(str(y))) for y in YEARS)) for n, r in rows.items()))
        add_table(lines, ("策略", "10 bps", "20 bps", "30 bps", "淨報酬 CI", "超額 B0 CI",
                          "超額 B1 CI", "超額隨機 p50 CI", "Sharpe CI"),
                  ((n, *(percent(track_data["sensitivity"][str(bps)][n]) for bps in COSTS),
                    *(ci(r["bootstrap"][k]) for k in ("net", "taiex", "buyhold", "random_p50")),
                    ci(r["bootstrap"]["sharpe"], number)) for n, r in rows.items()))
        lots = track_data["lot_audit"]
        add_table(lines, ("整張稽核", "Top 8 觀測", "單張超上限", "超上限且入選", "僅受硬上限", "目標不足一張"),
                  ((name, *(lots[name][k] for k in ("observations", "cap_block", "selected_cap_block", "cap_only",
                                                   "target_weight_block"))) for name in (*STRATEGIES, "all")))
        lines += ["各代號超上限次數為 " + ("、".join(f"{s} {n}" for s, n in lots["all"]["block_by_symbol"].items())
                                       or "無") + "。", ""]
    lines += ["## 60 日排名及切分", ""]
    add_table(lines, ("策略", "日期數", "IC", "RankIC", "ICIR", "RankICIR", "Top8−Bottom8"),
              ((name, q["days"], *(number(q[k]) for k in ("ic", "rank_ic", "icir", "rank_icir")), percent(q["spread"]))
               for name, row in report["ranking"].items() for q in (row["combined"],)))
    add_table(lines, ("驗證年度", "訓練樣本", "有效驗證", "預測"),
              ((r["year"], r["train"], r["validation"], r["predict"]) for r in report["folds"]))
    model = report["checkpoint"]
    lines += ["區間採 2,000 次循環 60 日區塊配對重抽樣。隨機主表使用最接近分位的實際路徑，"
              "成本敏感度及超額點估計使用 100 個控制的精確樣本分位。毛報酬加回同一批成交成本。", "",
              f"主模型生產查核版本 `{model['version_id']}`，最後一筆訓練標籤終點 {model['train_label_end']}。",
              f"凍結程式版本 `{FROZEN}`。權重合併 SHA-256 `{model['weights_sha256']}`，"
              f"尺度 SHA-256 `{model['scaler_sha256']}`。 [資料品質](oos_data_quality.md)"]
    render(REPORT, lines)
