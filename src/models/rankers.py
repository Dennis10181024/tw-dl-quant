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


MODEL_NAMES = ("ML1", "DL1", "DL2")
MODEL_VERSION = "phase2-ranking-v1"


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


def ranking_loss(scores, ranks, mask):
    """Equal date weights with per-date ListNet, Pearson IC, and Huber terms."""
    count = mask.sum(dim=1, keepdim=True).clamp_min(1)
    s_mean = (scores * mask).sum(dim=1, keepdim=True) / count
    r_mean = (ranks * mask).sum(dim=1, keepdim=True) / count
    s, r = (scores - s_mean) * mask, (ranks - r_mean) * mask
    ic = (s * r).sum(dim=1) / ((s.square().sum(1) + 1e-8) * (r.square().sum(1) + 1e-8)).sqrt()
    pred_dist = scores.masked_fill(~mask, -1e4).log_softmax(dim=1)
    label_dist = (3 * ranks).masked_fill(~mask, -1e4).softmax(dim=1)
    listnet = -(pred_dist * label_dist).sum(dim=1)
    huber = (F.smooth_l1_loss(scores.sigmoid(), ranks, reduction="none") * mask).sum(1) / count[:, 0]
    return (0.3 * listnet + 0.25 * (1 - ic) + 0.45 * huber).mean()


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


def _tree_fold(data, table, fold, training):
    import lightgbm as lgb

    train, val, predict = (np.asarray(fold[key]) for key in ("train", "validation", "predict"))
    y = data["y_rank"]
    predictions, curves = [], []
    checkpoints = sorted(set(range(10, training.rounds + 1, 10)) | {training.rounds})
    for seed in training.seeds:
        progress = {}
        booster = lgb.train(dict(objective="regression", metric="l2", learning_rate=0.035, num_leaves=15,
                                 min_data_in_leaf=50, feature_fraction=0.8, bagging_fraction=0.85,
                                 bagging_freq=1, lambda_l2=2, seed=seed, num_threads=4,
                                 deterministic=True, force_col_wise=True, verbosity=-1),
                            lgb.Dataset(table[train], label=y[train]), num_boost_round=training.rounds,
                            valid_sets=[lgb.Dataset(table[train], label=y[train]), lgb.Dataset(table[val], label=y[val])],
                            valid_names=["train", "validation"], callbacks=[lgb.record_evaluation(progress)])
        predictions.append(booster.predict(table[predict], num_threads=4))
        curves.append([(progress["train"]["l2"][step - 1], progress["validation"]["l2"][step - 1],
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


def _net_fold(data, fold, architecture, device, training):
    train, val, predict = (np.asarray(fold[key]) for key in ("train", "validation", "predict"))
    seq, tab = data["X_seq"], data["X_tab"]
    mean, std = fit_sequence_scaler(seq, train)

    def tensor(values):
        return torch.as_tensor(values, device=device, dtype=torch.float32)

    seq = tensor(np.nan_to_num((seq - mean) / std, nan=0.0).clip(-12, 12))
    tab = tensor(np.nan_to_num(tab, nan=0.5))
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
        model = architecture().to(device)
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
        curves.append(history)
    diagnostics = _curve(data, val, range(1, training.epochs + 1), curves)
    return np.mean(predictions, axis=0), diagnostics, diagnostics[-1]["train_loss"]


def train_bundle(bundle: Path, out: Path, device="auto", training=Training()):
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:2")
    selected = select_device(device)
    torch.set_num_threads(4)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    data, folds, meta = load_bundle(bundle)
    out.mkdir(parents=True, exist_ok=True)
    table = np.column_stack((data["X_tab"], sequence_summary(data["X_seq"])))
    versions = {name: version(name) for name in ("torch", "lightgbm", "numpy", "scipy", "pyarrow")}
    run = dict(model_version=MODEL_VERSION, bundle_sha256=meta["bundle_sha256"], device=str(selected),
               gpu=torch.cuda.get_device_name(selected) if selected.type == "cuda" else None,
               versions=versions, deterministic=torch.are_deterministic_algorithms_enabled(),
               training=asdict(training), fold_curves={})
    model_scores = {name: np.full(len(data["y_rank"]), np.nan) for name in MODEL_NAMES}
    for fold in folds:
        print(f"Fold {fold['year']} train={len(fold['train'])} validation={len(fold['validation'])} "
              f"predict={len(fold['predict'])}", flush=True)
        for name, architecture in zip(MODEL_NAMES, (None, TCNRankerNet, GRURankerNet), strict=True):
            if architecture:
                scores, curve, loss = _net_fold(data, fold, architecture, selected, training)
            else:
                scores, curve, loss = _tree_fold(data, table, fold, training)
            if not np.isfinite(scores).all():
                raise ValueError(f"Non-finite predictions for {name} in {fold['year']}")
            model_scores[name][fold["predict"]] = scores
            run["fold_curves"].setdefault(str(fold["year"]), {})[name] = curve
            print(f"  {name} train_loss={loss:.5f} val_RankIC={curve[-1]['rank_ic']}", flush=True)
    rows = np.concatenate([fold["predict"] for fold in folds])
    scores = {model: model_scores[model][rows] for model in MODEL_NAMES}
    dates = data["dates"][data["signal_index"][rows]]
    arrow = pa.table({"signal_date": pa.array(dates.astype("datetime64[D]"), type=pa.date32()),
                      "symbol": data["symbols"][data["symbol_index"][rows]], "fold": [int(d[:4]) for d in dates],
                      **scores}).replace_schema_metadata({b"bundle_sha256": meta["bundle_sha256"].encode(),
                                                         b"model_version": MODEL_VERSION.encode()})
    pq.write_table(arrow, out / "oof_rank_predictions.parquet", compression="zstd")
    (out / "training_diagnostics.json").write_text(json.dumps(run, indent=2, allow_nan=False), encoding="utf-8")
    return run
