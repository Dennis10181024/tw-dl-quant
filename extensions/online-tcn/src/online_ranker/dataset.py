"""Load the sealed original bundle or a separately pinned research bundle."""

from datetime import date, timedelta
from hashlib import sha256
import json
import re

import numpy as np

from ml_dataset.ranking_dataset_v25 import (
    EMBARGO, FILES, HORIZON, LENGTH, SEQ, SNAPSHOT, TAB_V25, load_bundle_v25,
    save_bundle_v25, walk_forward_v25,
)
from twquant.config import DEVELOPMENT_START, HOLDOUT
from twquant.sources import write_json


def digest(path):
    with path.open("rb") as stream:
        from hashlib import file_digest

        return file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def load(folder, expected_snapshot, *, synthetic=False):
    bundle, metadata, split = (folder / name for name in FILES)
    meta = read(metadata)
    manifest_path = folder / "dataset_manifest.json"
    hashes = {name: digest(folder / name) for name in FILES}
    if expected_snapshot != meta.get("snapshot") or not re.fullmatch(r"[0-9a-f]{20}", expected_snapshot):
        raise ValueError("Bundle does not match the explicitly configured snapshot")
    if list((meta.get("schema_version"), meta.get("sequence_length"), meta.get("target_horizon"),
             meta.get("embargo"), meta.get("anchor_stride"))) != [25, LENGTH, HORIZON, EMBARGO, 5]:
        raise ValueError("Unexpected Phase 2.5 schema version, stride or horizon")
    if (meta.get("X_seq") != list(SEQ) or meta.get("X_tab") != list(TAB_V25)
            or meta.get("bundle_sha256") != hashes[bundle.name] or meta.get("folds_sha256") != hashes[split.name]
            or meta.get("synthetic") is not synthetic):
        raise ValueError("Dataset checksum, ordered features or data type mismatch")
    if expected_snapshot == SNAPSHOT:
        data, folds, _ = load_bundle_v25(folder)
        manifest = dict(route="A", synthetic=False, snapshot=SNAPSHOT, exploratory=False,
                        provenance="Original strict load_bundle_v25 contract", bundle_files=hashes)
    else:
        manifest = read(manifest_path)
        if (manifest.get("snapshot") != expected_snapshot or manifest.get("bundle_files") != hashes
                or manifest.get("synthetic") is not synthetic):
            raise ValueError("Dataset manifest identity or file checksum mismatch")
        if synthetic:
            if manifest.get("route") != "synthetic_smoke":
                raise ValueError("Synthetic bundles require their own smoke provenance")
        else:
            evidence = manifest.get("market_manifest", {})
            if (manifest.get("route") not in {"B", "C"} or evidence.get("snapshot") != expected_snapshot
                    or evidence.get("quality", {}).get("critical") != [] or evidence.get("synthetic") is not False
                    or not evidence.get("sources")):
                raise ValueError("Reconstructions require an independently identified, verified market snapshot")
        with np.load(bundle, allow_pickle=False) as contents:
            data = dict(contents)
        folds = read(split)
    signal, target, stock, rank, returns, excess = (data[k] for k in (
        "signal_index", "target_end_index", "symbol_index", "y_rank_60d", "y_return", "y_excess"))
    n = len(signal)
    dates = tuple(map(date.fromisoformat, data["dates"]))
    symbols = list(map(str, data["symbols"]))
    valid = np.isfinite(rank)
    if (not n or not dates or not DEVELOPMENT_START <= dates[0] <= dates[-1] < HOLDOUT
            or not all(any(d.year == y for d in dates) for y in range(2019, 2024))
            or dates != tuple(sorted(set(dates))) or len(set(symbols)) != len(symbols)
            or len(symbols) < (4 if synthetic else 12)
            or data["X_seq"].shape != (n, LENGTH, len(SEQ)) or data["X_tab"].shape != (n, len(TAB_V25))
            or any(a.shape != (n,) for a in (target, stock, signal, rank, returns, excess, data["r2"]))
            or any(a.dtype.kind not in "iu" for a in (signal, target, stock))
            or (signal < LENGTH - 1).any() or (signal >= len(dates)).any()
            or (stock < 0).any() or (stock >= len(symbols)).any()
            or (np.diff(signal * len(symbols) + stock) <= 0).any()
            or not np.array_equal(target, np.where(signal + HORIZON + 1 < len(dates), signal + HORIZON + 1, -1))
            or np.any(valid & ((target < 0) | (rank < 0) | (rank > 1)))
            or not np.array_equal(valid, np.isfinite(excess)) or np.any(valid & ~np.isfinite(returns))
            or any(np.isinf(data[key]).any() for key in ("X_seq", "X_tab", "y_rank_60d", "y_return", "y_excess"))
            or meta["first_session"] != str(dates[0]) or meta["last_session"] != str(dates[-1])
            or meta["rows"] != n or meta["labelled_rows"] != valid.sum()
            or folds != walk_forward_v25(dates, signal, target, rank)):
        raise ValueError("Invalid data shapes, dates, labels, embargo or cross-sectional row order")
    if expected_snapshot != SNAPSHOT and not synthetic:
        if (manifest["symbols"] != symbols or manifest["labelled_rows"] != valid.sum()
                or manifest["first_session"] != str(dates[0]) or manifest["last_session"] != str(dates[-1])
                or manifest["market_manifest"]["symbols"] != symbols):
            raise ValueError("Reconstruction manifest does not correspond to the training data")
    data["y_rank"] = rank
    manifest = manifest | dict(symbols=symbols, first_session=str(dates[0]), last_session=str(dates[-1]),
                               features=dict(sequence=list(SEQ), tabular=list(TAB_V25)),
                               missing_fraction={k: np.isnan(data[k]).mean(axis=tuple(range(data[k].ndim-1))).tolist()
                                                 for k in ("X_seq", "X_tab")}, labelled_rows=int(valid.sum()))
    fingerprint = sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return data, manifest, fingerprint


def smoke_bundle(folder):
    """Small deterministic fixture. Dates are simulated weekdays, not exchange sessions."""
    calendar = []
    day = date(2017, 1, 2)
    while day < HOLDOUT:
        if day.weekday() < 5:
            calendar.append(day)
        day += timedelta(days=1)
    rng = np.random.default_rng(917)
    size = 6
    anchors = np.arange(20, len(calendar), 5)
    signal = np.repeat(anchors, size)
    by_day = rng.normal(0, 0.08, size=(len(anchors), size))
    rank_indices = np.argsort(np.argsort(by_day, axis=1), axis=1)
    target = np.where(signal + HORIZON + 1 < len(calendar), signal + HORIZON + 1, -1)
    actual = by_day.ravel().astype(np.float32)
    excess = (by_day - by_day.mean(1, keepdims=True)).ravel().astype(np.float32)
    rank = (rank_indices.ravel() / (size - 1)).astype(np.float32)
    for array in (actual, excess, rank):
        array[target < 0] = np.nan
    n = len(signal)
    table = rng.uniform(0, 1, size=(n, len(TAB_V25))).astype(np.float32)
    table[:, -4:] = np.repeat(rng.uniform(0, 1, size=(len(anchors), 4)), size, axis=0)
    arrays = dict(X_seq=rng.normal(size=(n, LENGTH, len(SEQ))).astype(np.float32), X_tab=table,
                  y_rank_60d=rank, y_return=actual, y_excess=excess, r2=table[:, 0],
                  signal_index=signal, target_end_index=target, symbol_index=np.tile(np.arange(size), len(anchors)),
                  dates=np.array([str(d) for d in calendar]), symbols=np.array([f"SIM{j}" for j in range(size)]))
    snapshot = sha256(b"online-tcn-smoke-fixture-v1").hexdigest()[:20]
    manifest = dict(snapshot=snapshot, synthetic=True, route="synthetic_smoke", exploratory=True,
                    limitations=["Seeded fixture with simulated exchange dates. Engineering smoke test only."])
    folds = walk_forward_v25(calendar, signal, target, rank)
    save_bundle_v25(folder, arrays, folds, manifest, {})
    manifest["bundle_files"] = {name: digest(folder / name) for name in FILES}
    write_json(folder / "dataset_manifest.json", manifest)
    return snapshot
