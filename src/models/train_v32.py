"""Expanded V3.2 rankers. No training is authorized until the bundle passes the universe gate."""

from datetime import date
import os
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from data_collector.v32_universe import FINAL
from ml_dataset.ranking_dataset import _instrument, percentile_rank
from ml_dataset.ranking_dataset_v25 import EMBARGO
from ml_dataset.ranking_dataset_v32 import TAB_V32, YEARS, fold_features, load_bundle_v32, sha_file
from models.rankers import (
    GRURankerNet, TCNRankerNet, Training, _tree_fold, _net_fold, fit_sequence_scaler, ranking_summary, select_device,
)
from strategies.clenow_momentum import clenow_scores
from twquant.sources import atomic, write_json


MIN_STOCKS = 120
MODELS = ("ML1_v32", "DL1_v32", "DL2_v32")
RULE = "R3_v32"
ENSEMBLE = "ENS3_v32"
BLEND = "ENS_ML_GRU"
SCORES = (RULE, *MODELS, ENSEMBLE, BLEND)
RULE_FEATURES = ("rev_3m_yoy", "op_margin_yoy", "trust_net_20d_ratio")
FIRST_TEST_YEAR = 2024


class UniverseGate(ValueError):
    pass


def require_universe(data, folds, meta):
    symbols = tuple(map(str, data["symbols"]))
    observed = len(set(symbols))
    if observed < MIN_STOCKS:
        raise UniverseGate(f"Expanded V3.2 universe has {observed}/{MIN_STOCKS} verified stocks")
    if (meta.get("synthetic") is not False or tuple(meta["symbols"]) != symbols or len(symbols) != observed
            or len(data["symbol_is_new"]) != observed or np.sum(~data["symbol_is_new"]) != 44
            or set(row["symbol"] for row in meta["memberships"]) != set(symbols)
            or str(data["dates"][-1]) != str(FINAL)
            or tuple(fold["year"] for fold in folds) != YEARS
            or any(not all(fold[role] for role in ("train", "validation", "predict")) for fold in folds)):
        raise UniverseGate("V3.2 verified universe, cutoff, or eight-fold protocol mismatch")


def full_table(data, fold, *, neural):
    view = {**fold, "predict": np.arange(len(data["X_tab"]))}
    return fold_features(data, view, "predict", neural=neural)[1]


def scoped_fold(data, train, validation, predict):
    days = np.unique(data["signal_index"][train])
    if not len(days) or not len(validation) or not len(predict):
        raise ValueError("Missing V3.2 fit, diagnostic, or scoring rows")
    macro = data["macro_by_date"][days]
    sd = macro.std(axis=0)
    return dict(train=train.tolist(), validation=validation.tolist(), predict=predict.tolist(),
                macro_scaler=dict(dates=len(days), mean=macro.mean(axis=0).tolist(),
                                  std=np.where(sd > 0, sd, 1).tolist()))


def production_fold(data):
    latest = len(data["dates"]) - 1
    ends, dates = data["target_end_index"], data["signal_index"]
    train = np.flatnonzero(np.isfinite(data["y_rank_60d"]) & (ends >= 0) & (ends < latest - EMBARGO))
    check = train[dates[train] >= dates[train].max() - 60]
    return scoped_fold(data, train, check, np.flatnonzero(dates == dates.max()))


def latest_scoring_rows(data, panel):
    """Attach only features at the verified final close, leaving their labels unavailable."""
    latest = len(data["dates"]) - 1
    if latest == data["signal_index"].max():
        return data
    if (tuple(map(str, panel.base.calendar)) != tuple(data["dates"])
            or tuple(panel.base.symbols) != tuple(data["symbols"])):
        raise ValueError("Production feature dates or issuers differ from the verified bundle")
    eligible = panel.base.eligible_features(latest)
    units = np.flatnonzero(eligible)
    if not len(units):
        raise ValueError("No eligible stock features at the latest verified close")
    seq, tab = panel.features(latest, eligible)
    extra = dict(X_seq=seq, X_tab=tab, signal_index=np.full(len(units), latest), symbol_index=units,
                 target_end_index=np.full(len(units), -1), y_excess=np.full(len(units), np.nan),
                 y_rank=np.full(len(units), np.nan), y_rank_60d=np.full(len(units), np.nan))
    return data | {name: np.concatenate((data[name], value.astype(data[name].dtype))) for name, value in extra.items()}


def legacy_only_fold(data, first_test):
    """Freeze the first post-2023 fit and exclude new issuers from all fit groups."""
    new = data["symbol_is_new"][data["symbol_index"]]
    eligible = np.asarray(first_test["train"])
    train = eligible[~new[eligible]]
    days = data["signal_index"]
    first_test_day = min(days[first_test["predict"]])
    predict = np.flatnonzero(new & (days >= first_test_day))
    check = train[days[train] >= days[train].max() - 60]
    frozen = data["y_rank"].copy()
    for day in np.unique(days[train]):
        group = train[days[train] == day]
        frozen[group] = percentile_rank(data["y_return"][group])
    return {**data, "y_rank": frozen}, scoped_fold(data, train, check, predict)


def rule_values(cfg, market, data):
    if tuple(map(str, market.calendar)) != tuple(data["dates"]) or tuple(market.symbols) != tuple(data["symbols"]):
        raise ValueError("V3.2 rule baseline market keys differ from bundle keys")
    momentum = np.column_stack([clenow_scores(_instrument(cfg, market, symbol)[0][3], window=120)
                                for symbol in market.symbols])
    signal = momentum[data["signal_index"], data["symbol_index"]]
    columns = [TAB_V32.index(name) for name in RULE_FEATURES]
    return np.column_stack((signal, data["X_tab"][:, columns]))


def predict_fold(data, fold, rules, device, training, checkpoint=None):
    tree = full_table(data, fold, neural=False)
    neural = full_table(data, fold, neural=True)
    save_booster = None
    if checkpoint:
        def save_booster(seed, booster):
            atomic(checkpoint / f"ML1_v32-{seed}.txt", booster.model_to_string().encode("utf-8"))
    ml, _, _ = _tree_fold(data, tree, fold, training, ranker=True, save_booster=save_booster)
    output = {"ML1_v32": ml}
    for name, network in zip(MODELS[1:], (TCNRankerNet, GRURankerNet), strict=True):
        def save_weights(seed, state):
            temporary = checkpoint / f"{name}-{seed}.pt.tmp"
            torch.save(state, temporary)
            temporary.replace(checkpoint / f"{name}-{seed}.pt")

        output[name], _, _ = _net_fold(data, fold, network, device, training, tabular=neural,
                                        save_weights=save_weights if checkpoint else None)
    ids = np.asarray(fold["predict"])
    frame = pd.DataFrame(dict(signal_date=pd.to_datetime(data["dates"][data["signal_index"][ids]]).date,
                              symbol=data["symbols"][data["symbol_index"][ids]],
                              new_stock=data["symbol_is_new"][data["symbol_index"][ids]],
                              y_excess=data["y_excess"][ids], **output))
    groups = frame.groupby("signal_date", sort=False)
    score_ranks = groups[list(MODELS)].rank(pct=True)
    frame[ENSEMBLE] = score_ranks.mean(axis=1)
    frame[BLEND] = score_ranks[[MODELS[0], MODELS[2]]].mean(axis=1)
    frame[RULE] = 0.0
    for group in groups.indices.values():
        values = rules[ids[group]]
        ranked = np.column_stack([percentile_rank(column) for column in values.T])
        frame.loc[group, RULE] = np.nan_to_num(ranked, nan=.5).mean(axis=1)
    return frame


def model_diagnostics(frame):
    result = {}
    for model in SCORES:
        daily = []
        for _, group in frame.groupby("signal_date"):
            observed = group[[model, "y_excess", "symbol"]].dropna()
            if len(observed) < 2:
                continue
            score, target = observed[model], observed["y_excess"]
            ic = float(score.corr(target)) if score.nunique() > 1 and target.nunique() > 1 else None
            rank_ic = float(score.rank().corr(target.rank())) if ic is not None else None
            sorted_y = observed.sort_values([model, "symbol"])["y_excess"]
            spread = float(sorted_y.iloc[-10:].mean() - sorted_y.iloc[:10].mean()) if len(sorted_y) >= 20 else None
            daily.append(dict(ic=ic, rank_ic=rank_ic, spread=spread))
        result[model] = ranking_summary(daily)
    return result


def write_frame(frame, path):
    temporary = path.with_suffix(".parquet.tmp")
    frame.to_parquet(temporary, index=False)
    temporary.replace(path)


def train(folder: Path, cfg, market, latest_panel, device="cuda", training=Training()):
    data, folds, meta = load_bundle_v32(folder)
    require_universe(data, folds, meta)
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:2")
    torch.use_deterministic_algorithms(True)
    device = select_device(device)
    out = folder / "models"
    out.mkdir(parents=True, exist_ok=True)
    data["y_rank"] = data["y_rank_60d"]
    production = latest_scoring_rows(data, latest_panel)
    rules = rule_values(cfg, market, production)
    version = meta["bundle_sha256"]
    frames = []
    for fold in folds:
        print(f"V3.2b fit {fold['year']} on {device}", flush=True)
        frame = predict_fold(data, fold, rules, device, training)
        frames.append(frame.assign(fold=fold["year"]))
    oof = pd.concat(frames, ignore_index=True)
    frozen_data, freeze = legacy_only_fold(data, next(f for f in folds if f["year"] == FIRST_TEST_YEAR))
    pure = predict_fold(frozen_data, freeze, rules, device, training)
    fit = production_fold(production)
    prod = predict_fold(production, fit, rules, device, training, checkpoint=out)
    mean, std = fit_sequence_scaler(data["X_seq"], np.asarray(fit["train"]))
    before = date(FIRST_TEST_YEAR, 1, 1)
    frames = {"oof": oof, "new_stocks_frozen": pure, "production_scores": prod.drop(columns="y_excess")}
    for name, frame in frames.items():
        write_frame(frame, out / f"{name}.parquet")
    report = dict(bundle_sha256=version, folds_sha256=meta["folds_sha256"], device=str(device),
                  gpu=torch.cuda.get_device_name(device) if device.type == "cuda" else None,
                  seeds=list(training.seeds), rounds=training.rounds, epochs=training.epochs,
                  inputs={"tabular": list(TAB_V32), "sequence": meta["X_seq"]},
                  production=dict(macro_scaler=fit["macro_scaler"], seq_mean=mean.tolist(), seq_std=std.tolist(),
                                  trained_target_end=str(data["dates"][data["target_end_index"][fit["train"]].max()]),
                                  as_of=str(data["dates"][-1]), score_date=str(prod.signal_date.max())),
                  outputs={name: sha_file(out / f"{name}.parquet") for name in frames},
                  checkpoints={p.name: sha_file(p) for p in out.iterdir()
                               if p.suffix in {".txt", ".pt"} and p.name.startswith(MODELS)},
                  diagnostics={"Dev (2019–2023)": model_diagnostics(oof[oof.signal_date < before]),
                               "Full Semi-OOS (2024–2026)": model_diagnostics(oof[oof.signal_date >= before]),
                               "New-Stocks-Only Pure OOS (2024–2026)": model_diagnostics(pure)})
    write_json(out / "training.json", report)
    return report
