"""Shared LightGBM, TCN and GRU training for the local and Colab entry points."""

from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
import json
import os
import random

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.stats import rankdata
import torch
from torch import nn
from torch.nn import functional as F
from torch.nn.utils.parametrizations import weight_norm

from ml_dataset.ranking_dataset import LENGTH, SEQ, TAB, load_bundle
from ml_dataset.ranking_dataset import percentile_rank
from ml_dataset.ranking_dataset_v25 import MACRO_SLICE, REVENUE_SLICE, load_bundle_v25


MODEL_NAMES = ("ML1", "DL1", "DL2")
MODEL_VERSION = "phase2-ranking-v1"
V25_NAMES = ("ML1_v25", "DL1_v25", "DL2_v25")
V25_VERSION = "phase25-ranking-v1"


@dataclass(frozen=True)
class Training:
    seeds: tuple[int, ...] = (17, 41, 73)
    epochs: int = 20
    days_per_batch: int = 16
    learning_rate: float = 0.001
    rounds: int = 120


def select_device(value):
    if value == "auto":
        value = "cuda" if torch.cuda.is_available() else "cpu"
    if value not in {"cuda", "cpu"} or (value == "cuda" and not torch.cuda.is_available()):
        raise ValueError(f"Device unavailable: {value}")
    return torch.device(value)


class CausalBlock(nn.Module):
    def __init__(self, inputs, channels, dilation):
        super().__init__()
        self.pad = 2 * dilation
        self.conv1 = weight_norm(nn.Conv1d(inputs, channels, 3, dilation=dilation))
        self.conv2 = weight_norm(nn.Conv1d(channels, channels, 3, dilation=dilation))
        self.dropout = nn.Dropout1d(0.25)
        self.skip = nn.Conv1d(inputs, channels, 1) if inputs != channels else nn.Identity()

    def forward(self, x):
        hidden = self.dropout(F.gelu(self.conv1(F.pad(x, (self.pad, 0)))))
        hidden = self.dropout(F.gelu(self.conv2(F.pad(hidden, (self.pad, 0)))))
        return F.gelu(hidden + self.skip(x))


def tab_branch(tabular):
    return nn.Sequential(nn.LayerNorm(tabular), nn.Linear(tabular, 32), nn.GELU(), nn.Dropout(0.3))


class TCNRankerNet(nn.Module):
    def __init__(self, channels=len(SEQ), tabular=len(TAB), length=LENGTH):
        super().__init__()
        self.temporal = nn.Sequential(CausalBlock(channels, 32, 1), CausalBlock(32, 32, 2),
                                      CausalBlock(32, 32, 4), nn.Flatten(),
                                      nn.Linear(32 * length, 64), nn.GELU())
        self.tabular = tab_branch(tabular)
        self.head = nn.Sequential(nn.Linear(96, 32), nn.GELU(), nn.Dropout(0.3), nn.Linear(32, 1))

    def forward(self, sequence, tabular):
        return self.head(torch.cat((self.temporal(sequence.transpose(1, 2)), self.tabular(tabular)), 1)).squeeze(-1)


class GRURankerNet(nn.Module):
    def __init__(self, channels=len(SEQ), tabular=len(TAB)):
        super().__init__()
        self.gru = nn.GRU(channels, 32, batch_first=True)
        self.attention = nn.Sequential(nn.Linear(32, 32), nn.Tanh(), nn.Linear(32, 1))
        self.tabular = tab_branch(tabular)
        self.head = nn.Sequential(nn.Linear(64, 32), nn.GELU(), nn.Dropout(0.3), nn.Linear(32, 1))

    def forward(self, sequence, tabular):
        hidden, _ = self.gru(sequence)
        weight = self.attention(hidden).softmax(dim=1)
        return self.head(torch.cat(((hidden * weight).sum(dim=1), self.tabular(tabular)), 1)).squeeze(-1)


def ranking_loss(scores, ranks, mask, *, reduction="mean"):
    """Combine ListNet, Pearson IC, and Huber terms per date."""
    count = mask.sum(dim=1, keepdim=True).clamp_min(1)
    s_mean = (scores * mask).sum(dim=1, keepdim=True) / count
    r_mean = (ranks * mask).sum(dim=1, keepdim=True) / count
    s, r = (scores - s_mean) * mask, (ranks - r_mean) * mask
    ic = (s * r).sum(dim=1) / ((s.square().sum(1) + 1e-8) * (r.square().sum(1) + 1e-8)).sqrt()
    pred_dist = scores.masked_fill(~mask, -1e4).log_softmax(dim=1)
    label_dist = (3 * ranks).masked_fill(~mask, -1e4).softmax(dim=1)
    listnet = -(pred_dist * label_dist).sum(dim=1)
    huber = (F.smooth_l1_loss(scores.sigmoid(), ranks, reduction="none") * mask).sum(1) / count[:, 0]
    daily = 0.3 * listnet + 0.25 * (1 - ic) + 0.45 * huber
    if reduction == "none":
        return daily
    if reduction != "mean":
        raise ValueError(f"Unsupported ranking loss reduction: {reduction}")
    return daily.mean()


def fit_sequence_scaler(sequence, train):
    values = sequence[train].astype(np.float64)
    n = np.isfinite(values).sum(axis=(0, 1))
    mean = np.divide(np.nansum(values, axis=(0, 1)), n, out=np.zeros_like(n, dtype=float), where=n > 0)
    var = np.divide(np.nansum((values - mean) ** 2, axis=(0, 1)), n,
                    out=np.ones_like(mean), where=n > 0)
    return mean, np.maximum(var, 1e-12) ** 0.5


def sequence_summary(sequence):
    valid = np.isfinite(sequence)
    n = valid.sum(axis=1)
    mean = np.divide(np.nansum(sequence, axis=1), n, out=np.full_like(n, np.nan, dtype=float), where=n > 0)
    variance = np.divide(np.nansum((sequence - mean[:, None, :]) ** 2, axis=1), n,
                         out=np.full_like(mean, np.nan), where=n > 0)
    return np.concatenate((sequence[:, -1], mean, np.sqrt(variance)), axis=1)


def grouped_indices(data, indices):
    indices = np.asarray(indices)
    dates = data["signal_index"][indices]
    return np.split(indices, np.flatnonzero(np.diff(dates)) + 1) if len(indices) else []


def _collate(data, indices, device):
    groups = grouped_indices(data, indices)
    rows = np.zeros((len(groups), max(map(len, groups))), dtype=np.int64)
    mask = np.zeros(rows.shape, dtype=bool)
    for j, group in enumerate(groups):
        rows[j, :len(group)] = group
        mask[j, :len(group)] = True
    return torch.as_tensor(rows, device=device), torch.as_tensor(mask, device=device)


def _correlation(x, y):
    x = x - x.mean()
    y = y - y.mean()
    xy = float(np.linalg.norm(x) * np.linalg.norm(y))
    return float(x @ y / xy) if xy > 0 else None


def daily_ranking(data, indices, predictions):
    """Forecast scores against raw next-window returns; spread uses disjoint tails."""
    groups = grouped_indices(data, indices)
    offset = 0
    result = []
    for group in groups:
        score = np.asarray(predictions[offset:offset + len(group)], dtype=float)
        realized = data["y_excess"][group].astype(float)
        offset += len(group)
        valid = np.isfinite(score) & np.isfinite(realized)
        score, realized = score[valid], realized[valid]
        if len(score) < 2:
            continue
        order = np.argsort(score, kind="stable")
        result.append(dict(date=str(data["dates"][data["signal_index"][group[0]]]),
                           ic=_correlation(score, realized), rank_ic=_correlation(rankdata(score), rankdata(realized)),
                           spread=float(realized[order[-8:]].mean() - realized[order[:8]].mean())
                           if len(order) >= 16 else None))
    return result


def ranking_summary(daily):
    def stats(key):
        values = np.array([r[key] for r in daily if r[key] is not None])
        mean = float(values.mean()) if len(values) else None
        sd = values.std(ddof=1) if len(values) > 1 else 0.0
        return mean, float(mean / sd) if sd else None

    ic, icir = stats("ic")
    rank_ic, rank_icir = stats("rank_ic")
    return dict(days=len(daily), ic=ic, icir=icir, rank_ic=rank_ic, rank_icir=rank_icir,
                spread=stats("spread")[0])


def _tree_fold(data, table, fold, training, *, ranker=False):
    import lightgbm as lgb

    train, val, predict = (np.asarray(fold[key]) for key in ("train", "validation", "predict"))
    y = data["y_rank"]
    if ranker:
        grades = np.zeros(len(y), dtype=np.int32)
        labelled = np.isfinite(y)
        grades[labelled] = np.round(y[labelled] * 15).astype(np.int32)
        groups = {key: list(map(len, grouped_indices(data, rows))) for key, rows in
                  (("train", train), ("validation", val))}
        target = grades
        objective = dict(objective="lambdarank", metric="ndcg", eval_at=[8])
        metric = "ndcg@8"
    else:
        target = y
        groups = dict(train=None, validation=None)
        objective = dict(objective="regression", metric="l2")
        metric = "l2"
    predictions, curves = [], []
    checkpoints = sorted(set(range(10, training.rounds + 1, 10)) | {training.rounds})
    for seed in training.seeds:
        progress = {}
        training_set = lgb.Dataset(table[train], label=target[train], group=groups["train"])
        validation_set = lgb.Dataset(table[val], label=target[val], group=groups["validation"])
        booster = lgb.train(dict(**objective, learning_rate=0.035, num_leaves=15,
                                 min_data_in_leaf=50, feature_fraction=0.8, bagging_fraction=0.85,
                                 bagging_freq=1, lambda_l2=2, seed=seed, num_threads=4,
                                 deterministic=True, force_col_wise=True, verbosity=-1),
                            training_set, num_boost_round=training.rounds,
                            valid_sets=[training_set, validation_set],
                            valid_names=["train", "validation"], callbacks=[lgb.record_evaluation(progress)])
        predictions.append(booster.predict(table[predict], num_threads=4))
        train_curve, val_curve = (np.asarray(progress[name][metric]) for name in ("train", "validation"))
        if ranker:
            train_curve, val_curve = 1 - train_curve, 1 - val_curve
        curves.append([(train_curve[step - 1], val_curve[step - 1],
                        booster.predict(table[val], num_iteration=step, num_threads=4)) for step in checkpoints])
    diagnostics = _curve(data, val, checkpoints, curves)
    training_loss = np.mean([c[-1][0] for c in curves])
    return np.mean(predictions, axis=0), diagnostics, float(training_loss)


def _curve(data, val, steps, curves):
    output = []
    for step, items in zip(steps, zip(*curves), strict=True):
        train_loss, val_loss, raw_score = zip(*items)
        daily = daily_ranking(data, val, np.mean(raw_score, axis=0))
        output.append(dict(step=int(step), train_loss=float(np.mean(train_loss)),
                           validation_loss=float(np.mean(val_loss)), **ranking_summary(daily)))
    return output


def _net_fold(data, fold, architecture, device, training, *, tabular=None, save_weights=None):
    train, val, predict = (np.asarray(fold[key]) for key in ("train", "validation", "predict"))
    seq, tab = data["X_seq"], data["X_tab"]
    mean, std = fit_sequence_scaler(seq, train)

    def tensor(values):
        return torch.as_tensor(values, device=device, dtype=torch.float32)

    seq = tensor(np.nan_to_num((seq - mean) / std, nan=0.0).clip(-12, 12))
    tab = tensor(np.nan_to_num(tab, nan=0.5) if tabular is None else tabular)
    target = tensor(np.nan_to_num(data["y_rank"], nan=0.0))
    train_rows, train_mask = _collate(data, train, device)
    val_rows, val_mask = _collate(data, val, device)
    predict_rows = torch.as_tensor(predict, device=device)
    predictions, curves = [], []

    def grouped_forward(model, rows):
        return model(seq[rows].flatten(0, 1), tab[rows].flatten(0, 1)).reshape(rows.shape)

    for seed in training.seeds:
        random.seed(seed)
        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)
        model = (architecture() if tabular is None else architecture(tabular=tab.shape[1])).to(device)
        optimizer = torch.optim.AdamW(model.parameters(), lr=training.learning_rate, weight_decay=0.01)
        history = []
        for _ in range(training.epochs):
            model.train()
            trainings = []
            permutation = torch.as_tensor(rng.permutation(len(train_rows)), device=device)
            for batch in permutation.split(training.days_per_batch):
                rows, mask = train_rows[batch], train_mask[batch]
                optimizer.zero_grad(set_to_none=True)
                loss = ranking_loss(grouped_forward(model, rows), target[rows], mask)
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 2.0)
                optimizer.step()
                trainings.append(loss.detach())
            model.eval()
            with torch.no_grad():
                raw = grouped_forward(model, val_rows)
                valid_loss = ranking_loss(raw, target[val_rows], val_mask)
                history.append((float(torch.stack(trainings).mean()), float(valid_loss), raw[val_mask].cpu().numpy()))
        with torch.no_grad():
            predictions.append(torch.cat([model(seq[rows], tab[rows]) for rows in predict_rows.split(1024)]).cpu().numpy())
        if save_weights is not None:
            save_weights(seed, {key: value.detach().cpu() for key, value in model.state_dict().items()})
        curves.append(history)
    diagnostics = _curve(data, val, range(1, training.epochs + 1), curves)
    return np.mean(predictions, axis=0), diagnostics, diagnostics[-1]["train_loss"]


def tabular_v25(data, train):
    """Use one observation per training date for macro and mask revenue for DL."""
    tab = data["X_tab"].astype(np.float64)
    train = np.asarray(train)
    _, first = np.unique(data["signal_index"][train], return_index=True)
    daily = tab[train[first], MACRO_SLICE]
    mean, std = daily.mean(axis=0), daily.std(axis=0)
    if not np.isfinite(daily).all():
        raise ValueError("Missing macro training values")
    std = np.where(std > 0, std, 1.0)
    revenue = tab[:, REVENUE_SLICE]
    rev_mean, rev_std = fit_sequence_scaler(revenue[:, None, :], train)
    audit = dict(dates=len(daily), macro_mean=mean.tolist(), macro_std=std.tolist(),
                 revenue_mean=rev_mean.tolist(), revenue_std=rev_std.tolist())
    tab, net = apply_tabular_v25(tab, audit)
    return tab, net, audit


def apply_tabular_v25(tab, audit):
    tab = tab.astype(np.float64, copy=True)
    tab[:, MACRO_SLICE] = (tab[:, MACRO_SLICE] - np.asarray(audit["macro_mean"])) / audit["macro_std"]
    revenue = tab[:, REVENUE_SLICE]
    observed = np.isfinite(revenue)
    standardized = ((revenue - np.asarray(audit["revenue_mean"])) / audit["revenue_std"]).clip(-12, 12)
    net = np.nan_to_num(tab, nan=0.5)
    net[:, REVENUE_SLICE] = np.where(observed, standardized, 0)
    return tab, np.column_stack((net, observed))


def ensemble_ranks(data, rows, left, right):
    result = np.empty(len(rows))
    offset = 0
    for group in grouped_indices(data, rows):
        current = slice(offset, offset + len(group))
        result[current] = 0.5 * (percentile_rank(left[current]) + percentile_rank(right[current]))
        offset += len(group)
    return result


def train_bundle(bundle: Path, out: Path, device="auto", training=Training(), *, phase25=False,
                 prepared=None, primary_checkpoint=None):
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:2")
    selected = select_device(device)
    torch.set_num_threads(4)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    loader = load_bundle_v25 if phase25 else load_bundle
    data, folds, meta = loader(bundle) if prepared is None else prepared
    out.mkdir(parents=True, exist_ok=True)
    sequence_stats = sequence_summary(data["X_seq"])
    table = None if phase25 else np.column_stack((data["X_tab"], sequence_stats))
    model_names = V25_NAMES if phase25 else MODEL_NAMES
    model_version = V25_VERSION if phase25 else MODEL_VERSION
    versions = {name: version(name) for name in ("torch", "lightgbm", "numpy", "scipy", "pyarrow")}
    run = dict(model_version=model_version, bundle_sha256=meta["bundle_sha256"], device=str(selected),
               gpu=torch.cuda.get_device_name(selected) if selected.type == "cuda" else None,
               versions=versions, deterministic=torch.are_deterministic_algorithms_enabled(),
               training=asdict(training), fold_curves={})
    model_scores = {name: np.full(len(data["y_rank"]), np.nan) for name in model_names}
    for fold in folds:
        print(f"Fold {fold['year']} train={len(fold['train'])} validation={len(fold['validation'])} "
              f"predict={len(fold['predict'])}", flush=True)
        net = None
        if phase25:
            tab, net, audit = tabular_v25(data, fold["train"])
            table = np.column_stack((tab, sequence_stats))
            run.setdefault("preprocessing", {})[str(fold["year"])] = audit
            run["parameters"] = {name: sum(p.numel() for p in architecture(tabular=net.shape[1]).parameters())
                                 for name, architecture in zip(V25_NAMES[1:], (TCNRankerNet, GRURankerNet), strict=True)}
            run["tree_metric"] = "1-NDCG@8"
        for name, architecture in zip(model_names, (None, TCNRankerNet, GRURankerNet), strict=True):
            save_weights = None
            if primary_checkpoint is not None and fold is folds[-1] and name == "DL2_v25":
                primary_checkpoint.mkdir(parents=True, exist_ok=True)
                mean, std = fit_sequence_scaler(data["X_seq"], fold["train"])
                scaler = dict(audit, seq_mean=mean.tolist(), seq_std=std.tolist(), dl_width=net.shape[1])
                (primary_checkpoint / "scaler.json").write_text(json.dumps(scaler, sort_keys=True), encoding="utf-8")

                def save_weights(seed, state):
                    torch.save(state, primary_checkpoint / f"seed_{seed}.pt")

            if architecture:
                scores, curve, loss = _net_fold(data, fold, architecture, selected, training, tabular=net,
                                                save_weights=save_weights)
            else:
                scores, curve, loss = _tree_fold(data, table, fold, training, ranker=phase25)
            if not np.isfinite(scores).all():
                raise ValueError(f"Non-finite predictions for {name} in {fold['year']}")
            model_scores[name][fold["predict"]] = scores
            run["fold_curves"].setdefault(str(fold["year"]), {})[name] = curve
            print(f"  {name} train_loss={loss:.5f} val_RankIC={curve[-1]['rank_ic']}", flush=True)
    rows = np.concatenate([fold["predict"] for fold in folds])
    scores = {model: model_scores[model][rows] for model in model_names}
    if phase25:
        scores["R2"] = data["r2"][rows]
        scores["ENS1_v25"] = ensemble_ranks(data, rows, scores["ML1_v25"], scores["DL1_v25"])
    dates = data["dates"][data["signal_index"][rows]]
    arrow = pa.table({"signal_date": pa.array(dates.astype("datetime64[D]"), type=pa.date32()),
                      "symbol": data["symbols"][data["symbol_index"][rows]], "fold": [int(d[:4]) for d in dates],
                      **scores}).replace_schema_metadata({b"bundle_sha256": meta["bundle_sha256"].encode(),
                                                         b"model_version": model_version.encode()})
    prefix = "v25_" if phase25 else ""
    pq.write_table(arrow, out / f"{prefix}oof_rank_predictions.parquet", compression="zstd")
    (out / f"{prefix}training_diagnostics.json").write_text(json.dumps(run, indent=2, allow_nan=False),
                                                            encoding="utf-8")
    return run
