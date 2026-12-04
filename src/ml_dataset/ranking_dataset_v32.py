"""V3.2a 60-session ranking bundle with fold-local macro transformations."""

from dataclasses import asdict, dataclass
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from data_collector.v32_financials import FEATURES, financial_features
from data_collector.v32_universe import DEV_END, FINAL, START
from ml_dataset.ranking_dataset import LENGTH, SEQ, percentile_rank, rolling
from ml_dataset.ranking_dataset_v25 import (
    EMBARGO, HORIZON, MACRO, STOCK_COLUMNS, build_panel_v25, walk_forward_v25,
)
from portfolio.topk_vol_managed import label_opens
from twquant.sources import atomic, write_json


TRUST = ("trust_net_20d_ratio", "trust_net_60d_ratio", "trust_buy_streak_20d", "foreign_trust_agree_20d")
RANKED = (*STOCK_COLUMNS, *TRUST, *FEATURES)
FLAGS = ("rev_missing_flag", "fin_missing_flag", *(f"observed_{name}" for name in FEATURES))
TAB_V32 = (*RANKED, *FLAGS, *MACRO)
MACRO_SLICE = slice(len(RANKED) + len(FLAGS), len(TAB_V32))
FINANCIAL_SLICE = slice(len(STOCK_COLUMNS) + len(TRUST), len(RANKED))
DEV = "Dev"
SEMI_OOS = "Post-Phase3 Verification (Semi-OOS)"
YEARS = tuple(range(2019, 2027))
FILES = ("ranking_v32_bundle.npz", "metadata_v32.json", "folds_v32.json")


def trust_signals(foreign, trust, volume):
    """Use complete exchange-session windows. Missing days do not become zero flows."""
    f20 = rolling(foreign, 20, np.sum)
    t20, t60 = (rolling(trust, n, np.sum) for n in (20, 60))
    v20, v60 = (rolling(volume, n, np.mean) for n in (20, 60))
    streak = rolling(np.where(np.isfinite(trust), trust > 0, np.nan), 20, np.mean)
    known = np.isfinite(f20) & np.isfinite(t20)
    joint = np.where(known, np.where(np.sign(f20) == np.sign(t20), f20 + t20, 0), np.nan)
    return np.column_stack((ratio(t20, v20), ratio(t60, v60), streak, ratio(joint, v20)))


def ratio(numerator, denominator):
    return np.divide(numerator, denominator, out=np.full_like(numerator, np.nan, dtype=float),
                     where=np.isfinite(denominator) & (denominator > 0))


def trust_panel(cfg, market):
    pieces = []
    for symbol in market.symbols:
        f, t, v = np.full((3, len(market.calendar)), np.nan)
        for i, day in enumerate(market.calendar):
            key = day, symbol
            timestamp = datetime.combine(day, cfg.signal.decision_time)
            bar, flow = market.bars.get(key), market.flows.get(key)
            if bar is not None and bar.available_at is not None and bar.available_at <= timestamp:
                v[i] = bar.volume
            if flow is not None and flow.available_at <= timestamp:
                f[i], t[i] = flow.foreign, flow.trust
        pieces.append(trust_signals(f, t, v))
    return np.stack(pieces, axis=1)


@dataclass
class RankingPanel32:
    base: object
    ranked_fields: np.ndarray
    flags: np.ndarray

    def features(self, i, eligible):
        seq = self.base.sequence_daily[i - LENGTH + 1:i + 1, eligible].transpose(1, 0, 2)
        raw = self.ranked_fields[i, eligible]
        ranks = [percentile_rank(column) for column in raw.T]
        macro = np.broadcast_to(self.base.macro[i], (len(raw), len(MACRO)))
        return seq, np.column_stack((*ranks, self.flags[i, eligible], macro))


def build_panel_v32(cfg, market, revenue, filings):
    base = build_panel_v25(cfg, market, revenue)
    fundamentals = np.stack([financial_features(base.calendar, symbol, filings.get(symbol, ()))
                             for symbol in market.symbols], axis=1)
    estimates, fin_missing = fundamentals[:, :, :-1], fundamentals[:, :, -1]
    ranked_fields = np.concatenate((base.tabular[:, :, :len(STOCK_COLUMNS)],
                                    trust_panel(cfg, market), estimates), axis=-1)
    flags = np.concatenate((np.stack((base.tabular[:, :, -1], fin_missing), axis=-1),
                            np.isfinite(estimates)), axis=-1)
    return RankingPanel32(base, ranked_fields, flags)


def walk_forward_v32(calendar, signal, targets, ranks, macro):
    folds = walk_forward_v25(calendar, signal, targets, ranks, years=YEARS)
    for fold in folds:
        training = np.asarray(fold["train"], dtype=int)
        unique = np.unique(signal[training])
        daily = macro[unique]
        if not len(unique) or not np.isfinite(daily).all():
            raise ValueError(f"Invalid macro training panel for {fold['year']}")
        sd = daily.std(axis=0)
        fold.update(period=DEV if fold["year"] <= DEV_END.year else SEMI_OOS,
                    macro_scaler=dict(dates=len(unique), mean=daily.mean(axis=0).tolist(),
                                      std=np.where(sd > 0, sd, 1).tolist()))
    return folds


def fold_features(data, fold, role, *, neural=False):
    """Return fold-specific X_tab with standardized macro. Trees retain NaN."""
    if role not in {"train", "validation", "predict"}:
        raise ValueError(f"Unknown dataset role {role}")
    row_ids = np.asarray(fold[role], dtype=int)
    tab = data["X_tab"][row_ids].copy()
    scaler = fold["macro_scaler"]
    tab[:, MACRO_SLICE] = (tab[:, MACRO_SLICE] - scaler["mean"]) / scaler["std"]
    if neural:
        tab[:, FINANCIAL_SLICE] = np.nan_to_num(tab[:, FINANCIAL_SLICE], nan=0)
        tab = np.nan_to_num(tab, nan=.5)
    return data["X_seq"][row_ids], tab


def build_dataset_v32(cfg, market, upgraded):
    panel = upgraded.base
    dates = panel.calendar
    cols = ("X_seq", "X_tab", "y_rank_60d", "y_excess", "y_return", "symbol_index", "signal_index", "target_end_index")
    records = []
    for i in range(0, len(dates), 5):
        eligible = panel.eligible_features(i)
        if eligible.sum() < 2:
            continue
        feasible = np.flatnonzero(eligible)
        seq, tab = upgraded.features(i, eligible)
        end = i + HORIZON + 1
        raw = np.full(len(feasible), np.nan)
        if end >= len(dates) or dates[i] <= DEV_END < dates[end]:
            end = -1
        else:
            executed = label_opens(cfg, market, panel, i, end, feasible)
            accepted = np.isin(feasible, tuple(executed))
            stocks = feasible[accepted]
            raw[accepted] = panel.adjusted_open[end, stocks] / panel.adjusted_open[i + 1, stocks] - 1
        excess = raw - np.nanmean(raw) if np.isfinite(raw).sum() >= 2 else np.full_like(raw, np.nan)
        records.append((seq.astype(np.float32), tab.astype(np.float32), percentile_rank(excess).astype(np.float32),
                        excess.astype(np.float32), raw.astype(np.float32), feasible.astype(np.int32),
                        np.full(len(feasible), i, dtype=np.int32), np.full(len(feasible), end, dtype=np.int32)))
    if not records:
        raise ValueError("V3.2 has no eligible ranking dates")
    arrays = {name: np.concatenate(values) for name, values in zip(cols, zip(*records, strict=True), strict=True)}
    arrays.update(dates=np.array(dates, dtype="datetime64[D]").astype(str), symbols=np.array(panel.symbols),
                  macro_by_date=panel.macro.astype(np.float32))
    folds = walk_forward_v32(dates, arrays["signal_index"], arrays["target_end_index"], arrays["y_rank_60d"],
                             arrays["macro_by_date"])
    return arrays, folds


def verify_bundle(data, folds):
    n = len(data["signal_index"])
    dates = tuple(date.fromisoformat(x) for x in data["dates"])
    signal, ends, symbols, ranks = (data[k] for k in ("signal_index", "target_end_index", "symbol_index", "y_rank_60d"))
    if (not n or dates != tuple(sorted(set(dates))) or not START <= dates[0] <= dates[-1] <= FINAL
            or data["X_seq"].shape != (n, LENGTH, len(SEQ)) or data["X_tab"].shape != (n, len(TAB_V32))
            or ranks.shape != (n,) or np.any(signal % 5 != 0) or np.any(signal < LENGTH - 1)
            or np.any(signal >= len(dates)) or np.any((symbols < 0) | (symbols >= len(data["symbols"])))
            or np.any(np.diff(signal * len(data["symbols"]) + symbols) <= 0)):
        raise ValueError("V3.2 feature arrays have invalid shapes or row keys")
    possible = np.minimum(signal + HORIZON + 1, len(dates) - 1)
    days = np.array(dates, dtype="datetime64[D]")
    boundary = (days[signal] <= np.datetime64(DEV_END)) & (days[possible] > np.datetime64(DEV_END))
    expected = np.where((signal + HORIZON + 1 < len(dates)) & ~boundary, signal + HORIZON + 1, -1)
    if (not np.array_equal(ends, expected) or np.any(np.isfinite(ranks) & (ends < 0))
            or folds != walk_forward_v32(dates, signal, ends, ranks, data["macro_by_date"])):
        raise ValueError("V3.2 label horizon, embargo, scaling or Dev/Semi-OOS boundary differs from the protocol")
    return dates


def sha_file(path):
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def save_bundle_v32(folder, data, folds, market, original, source_audit):
    dates = verify_bundle(data, folds)
    original = set(original)
    is_new = np.array([symbol not in original for symbol in data["symbols"]], dtype=bool)
    folder.mkdir(parents=True, exist_ok=True)
    bundle, metadata, split = (folder / name for name in FILES)
    stream = NamedTemporaryFile(dir=folder, delete=False)
    staged = Path(stream.name)
    try:
        with stream:
            np.savez_compressed(stream, **data, symbol_is_new=is_new)
        staged.replace(bundle)
    finally:
        staged.unlink(missing_ok=True)
    atomic(split, json.dumps(folds, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    memberships = []
    for record in market.memberships:
        row = {k: v.isoformat() if isinstance(v, (date, datetime)) else v for k, v in asdict(record).items()}
        row["cohort"] = "original_44" if record.symbol in original else "new_v32"
        memberships.append(row)
    labelled = np.isfinite(data["y_rank_60d"])
    new_rows = is_new[data["symbol_index"]]
    result = dict(schema_version=32, synthetic=False, first_session=str(dates[0]), last_session=str(dates[-1]),
                  periods={DEV: [str(START), str(DEV_END)], SEMI_OOS: ["2024-01-01", str(FINAL)]},
                  X_seq=list(SEQ), X_tab=list(TAB_V32), macro=list(MACRO), sequence_length=LENGTH, stride=5,
                  label_horizon=HORIZON, label_entry_offset=1, label_exit_offset=HORIZON + 1, embargo=EMBARGO,
                  label_excess_reference="same-date equal-weight mean of executable stock returns",
                  rows=int(len(labelled)), labelled_rows=int(labelled.sum()),
                  newly_added_labelled_rows=int((new_rows & labelled).sum()),
                  symbols=list(data["symbols"]), memberships=memberships, source_audit=source_audit,
                  macro_storage="point-in-time raw by session; use fold_features() for train-only z score",
                  fold_counts=[{**{k: len(f[k]) for k in ("train", "validation", "predict")},
                                "year": f["year"], "period": f["period"],
                                "new_validation": int(new_rows[f["validation"]].sum()),
                                "new_predict": int(new_rows[f["predict"]].sum())} for f in folds],
                  bundle_sha256=sha_file(bundle), folds_sha256=sha_file(split))
    write_json(metadata, result)
    return result


def load_bundle_v32(folder):
    bundle, metadata, split = (folder / name for name in FILES)
    meta = json.loads(metadata.read_bytes())
    if (meta["schema_version"] != 32 or meta["X_seq"] != list(SEQ) or meta["X_tab"] != list(TAB_V32)
            or meta["bundle_sha256"] != sha_file(bundle) or meta["folds_sha256"] != sha_file(split)):
        raise ValueError("V3.2 bundle checksum or schema differs")
    with np.load(bundle, allow_pickle=False) as arrays:
        data = dict(arrays)
    folds = json.loads(split.read_bytes())
    verify_bundle(data, folds)
    return data, folds, meta
