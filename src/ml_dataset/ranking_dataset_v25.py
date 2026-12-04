"""Phase 2.5 features, tradable 60-day targets and sealed walk-forward splits."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json

import numpy as np

from data_collector.monthly_revenue import FIRST_MONTH, LAST_MONTH, shift_month
from ml_dataset.ranking_dataset import (
    LENGTH, REQUIRED_SEQ, SEQ, SNAPSHOT, TAB, Panel, anchor_indices, build_panel,
    lagged, percentile_rank, rolling,
)
from strategies.clenow_momentum import clenow_scores
from twquant.config import DEVELOPMENT_START, HOLDOUT
from twquant.sources import write_json


REVENUE = ("rev_yoy", "rev_mom", "rev_3m_yoy", "rev_accel", "rev_vs_12m")
MACRO = ("taiex_sma200_distance", "taiex_sma60_distance", "taiex_vol20", "breadth_sma100")
STOCK = (*TAB[:3], "momentum240", *TAB[3:12])
STOCK_COLUMNS = (*STOCK, *REVENUE)
TAB_V25 = (*STOCK_COLUMNS, "rev_missing_flag", *MACRO)
REVENUE_SLICE = slice(len(STOCK), len(STOCK_COLUMNS))
MACRO_SLICE = slice(len(STOCK_COLUMNS) + 1, len(TAB_V25))
REQUIRED_STOCK = [i for i, name in enumerate(STOCK) if name not in {"flow5", "flow20"}]
HORIZON, EMBARGO = 60, 60
FILES = ("ranking_v25_dev_bundle.npz", "metadata_v25.json", "folds_v25.json")


def available_index(calendar, month):
    deadline = shift_month(month, 1).replace(day=10)
    return bisect_right(calendar, deadline)


def revenue_features(calendar, values, *, cfg=None):
    """Align each feature to the latest *scheduled* month, including missing months."""
    if not calendar or (not cfg.admits_session(calendar[-1]) if cfg else calendar[-1] >= HOLDOUT):
        raise ValueError("Revenue features require a sealed development calendar")

    def at(month, offset=0):
        return values.get(shift_month(month, offset), np.nan)

    def growth(value, base):
        return value / base - 1 if base > 0 else np.nan

    result = np.full((len(calendar), 6), np.nan)
    result[:, -1] = 1
    last = max(LAST_MONTH, calendar[-1].replace(day=1))
    count = (last.year - FIRST_MONTH.year) * 12 + last.month - FIRST_MONTH.month + 1
    for i in range(count):
        month = shift_month(FIRST_MONTH, i)
        start = available_index(calendar, month)
        end = available_index(calendar, shift_month(month, 1))
        if start == end or not np.isfinite(at(month)):
            continue
        value = at(month)
        yoy = np.clip(growth(value, at(month, -12)), -0.8, 3.0)
        quarter_yoy = growth(sum(at(month, j) for j in range(-2, 1)),
                             sum(at(month, j) for j in range(-14, -11)))
        baseline = sum(at(month, j) for j in range(-11, 1)) / 12
        result[start:end] = (yoy, growth(value, at(month, -1)), quarter_yoy,
                             yoy - quarter_yoy, growth(value, baseline), 0)
    return result


@dataclass
class RankingPanel25(Panel):
    sma120: np.ndarray
    taiex_sma200: np.ndarray
    macro: np.ndarray
    rule_score: np.ndarray

    def eligible_features(self, i):
        if i < LENGTH - 1 or not np.isfinite(self.macro[i]).all():
            return np.zeros(len(self.symbols), dtype=bool)
        seq = self.sequence_daily[i - LENGTH + 1:i + 1]
        return (self.tradable[i] & np.isfinite(self.tabular[i][:, REQUIRED_STOCK]).all(axis=1)
                & np.isfinite(seq[:, :, REQUIRED_SEQ]).all(axis=(0, 2)))

    def features(self, i, eligible):
        seq = self.sequence_daily[i - LENGTH + 1:i + 1, eligible].transpose(1, 0, 2)
        raw = self.tabular[i, eligible]
        stock_ranks = [percentile_rank(column) for column in raw[:, :len(STOCK_COLUMNS)].T]
        macro = np.broadcast_to(self.macro[i], (len(raw), len(MACRO)))
        return seq, np.column_stack((*stock_ranks, raw[:, -1], macro))


def build_panel_v25(cfg, market, revenue):
    panel = build_panel(cfg, market)
    sma120, momentum240, trend120, fundamental = [], [], [], []
    for j, symbol in enumerate(panel.symbols):
        close = panel.close[:, j]
        sma120.append(rolling(close, 120, np.mean))
        momentum240.append(close / lagged(close, 240) - 1)
        trend120.append(clenow_scores(close, 120))
        fundamental.append(revenue_features(panel.calendar, revenue.get(symbol, {}), cfg=cfg))
    fundamental = np.stack(fundamental, axis=1)
    sma200 = rolling(panel.taiex, 200, np.mean)
    valid = panel.tradable & np.isfinite(panel.sma100) & np.isfinite(panel.close)
    count = valid.sum(axis=1)
    above = np.count_nonzero(valid & (panel.close > panel.sma100), axis=1)
    breadth = np.divide(above, count, out=np.full(len(count), np.nan), where=count > 0)
    macro = np.column_stack((panel.taiex / sma200 - 1,
                             panel.taiex / rolling(panel.taiex, 60, np.mean) - 1,
                             panel.taiex_vol20, breadth))
    tab = np.concatenate((panel.tabular[:, :, :3], np.stack(momentum240, axis=1)[:, :, None],
                          panel.tabular[:, :, 3:12], fundamental), axis=2)
    upgraded = RankingPanel25(**(vars(panel) | {"tabular": tab}), sma120=np.stack(sma120, axis=1),
                              taiex_sma200=sma200, macro=macro, rule_score=np.full_like(panel.close, np.nan))
    trend = np.stack(trend120, axis=1)
    for i in range(len(panel.calendar)):
        eligible = upgraded.eligible_features(i)
        growth = percentile_rank(fundamental[i, eligible, 2])
        upgraded.rule_score[i, eligible] = 0.5 * (percentile_rank(trend[i, eligible])
                                                   + np.nan_to_num(growth, nan=0.5))
    return upgraded


def walk_forward_v25(calendar, signal, target, ranks, *, years=range(2019, 2024)):
    labelled = np.isfinite(ranks)
    folds = []
    for year in years:
        start = next(i for i, d in enumerate(calendar) if d.year == year)
        end = next((i for i, d in enumerate(calendar) if d.year > year), len(calendar))
        predict = (signal >= start) & (signal < end)
        train = labelled & (target >= 0) & (target < start - EMBARGO)
        validation = predict & labelled & (target < end)
        folds.append(dict(year=year, validation_start=str(calendar[start]), validation_end=str(calendar[end - 1]),
                          train=np.flatnonzero(train).tolist(), validation=np.flatnonzero(validation).tolist(),
                          predict=np.flatnonzero(predict).tolist()))
    return folds


def build_dataset_v25(cfg, market, panel, *, years=range(2019, 2024)):
    from portfolio.topk_vol_managed import label_opens

    records = []
    for i in anchor_indices(panel.calendar):
        eligible = panel.eligible_features(i)
        if eligible.sum() < 2:
            continue
        stocks = np.flatnonzero(eligible)
        seq, tab = panel.features(i, eligible)
        end = i + HORIZON + 1
        raw = np.full(len(stocks), np.nan)
        if end < len(panel.calendar):
            accepted = np.isin(stocks, tuple(label_opens(cfg, market, panel, i, end, stocks)))
            opening = panel.adjusted_open[i + 1, stocks[accepted]]
            raw[accepted] = panel.adjusted_open[end, stocks[accepted]] / opening - 1
        else:
            end = -1
        centered = raw - np.nanmean(raw) if np.isfinite(raw).sum() >= 2 else np.full_like(raw, np.nan)
        records.append((seq, tab, percentile_rank(centered), centered, raw, stocks,
                        np.full(len(stocks), i), np.full(len(stocks), end), panel.rule_score[i, stocks]))

    fields = ("X_seq", "X_tab", "y_rank_60d", "y_excess", "y_return", "symbol_index",
              "signal_index", "target_end_index", "r2")
    if not records:
        raise ValueError("No eligible Phase 2.5 ranking dates")
    data = {name: np.concatenate(parts) for name, parts in zip(fields, zip(*records), strict=True)}
    for name in ("X_seq", "X_tab", "y_rank_60d", "y_excess", "y_return", "r2"):
        data[name] = data[name].astype(np.float32)
    data.update(dates=np.asarray(panel.calendar, dtype="datetime64[D]").astype(str),
                symbols=np.asarray(panel.symbols))
    return data, walk_forward_v25(panel.calendar, data["signal_index"], data["target_end_index"],
                                  data["y_rank_60d"], years=years)


def save_bundle_v25(folder, data, folds, manifest, revenue_audit):
    folder.mkdir(parents=True, exist_ok=True)
    bundle, metadata, split = (folder / name for name in FILES)
    np.savez_compressed(bundle, **data)
    write_json(split, folds)
    write_json(metadata, dict(schema_version=25, snapshot=manifest["snapshot"], synthetic=manifest["synthetic"],
                             rows=len(data["y_rank_60d"]), labelled_rows=int(np.isfinite(data["y_rank_60d"]).sum()),
                             X_seq=list(SEQ), X_tab=list(TAB_V25), macro=list(MACRO), sequence_length=LENGTH,
                             first_session=str(data["dates"][0]), last_session=str(data["dates"][-1]),
                             target_horizon=HORIZON, embargo=EMBARGO, anchor_stride=5, revenue=revenue_audit,
                             tabular_missing=np.isnan(data["X_tab"]).sum(axis=0).tolist(),
                             bundle_sha256=sha256(bundle.read_bytes()).hexdigest(),
                             folds_sha256=sha256(split.read_bytes()).hexdigest()))


def load_bundle_v25(folder):
    bundle, metadata, split = (folder / name for name in FILES)
    meta = json.loads(metadata.read_bytes())
    if (meta["schema_version"] != 25 or meta["snapshot"] != SNAPSHOT or meta["synthetic"]
            or meta["X_tab"] != list(TAB_V25) or meta["X_seq"] != list(SEQ)
            or sha256(bundle.read_bytes()).hexdigest() != meta["bundle_sha256"]
            or sha256(split.read_bytes()).hexdigest() != meta["folds_sha256"]):
        raise ValueError("Unexpected Phase 2.5 bundle provenance or checksum")
    with np.load(bundle, allow_pickle=False) as arrays:
        data = dict(arrays)
    folds = json.loads(split.read_bytes())
    days = tuple(map(date.fromisoformat, data["dates"]))
    signal, target, stock, ranks = (data[k] for k in ("signal_index", "target_end_index",
                                                    "symbol_index", "y_rank_60d"))
    n = len(signal)
    ids = signal * len(data["symbols"]) + stock
    if (not days or days != tuple(sorted(set(days))) or not DEVELOPMENT_START <= days[0] <= days[-1] < HOLDOUT
            or data["X_seq"].shape != (n, LENGTH, len(SEQ)) or data["X_tab"].shape != (n, len(TAB_V25))
            or ranks.shape != (n,) or meta["rows"] != n or not n
            or np.any(np.diff(ids) <= 0) or np.any((stock < 0) | (stock >= len(data["symbols"])))
            or np.any((signal < LENGTH - 1) | (signal >= len(days)))
            or not np.array_equal(target, np.where(signal + HORIZON + 1 < len(days), signal + HORIZON + 1, -1))
            or np.any((target == -1) & np.isfinite(ranks))
            or folds != walk_forward_v25(days, signal, target, ranks)):
        raise ValueError("Phase 2.5 bundle violates the horizon, purge or embargo")
    data["y_rank"] = ranks
    return data, folds, meta
