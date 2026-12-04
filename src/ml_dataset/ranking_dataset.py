"""Point-in-time Taiwan equity panel and purged walk-forward ranking bundle."""

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
import json

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.stats import rankdata

from strategies.clenow_momentum import clenow_scores
from twquant.config import DEVELOPMENT_START, HOLDOUT
from twquant.market import dec
from twquant.sources import write_json
from twquant.strategy import MovingAverage


SNAPSHOT = "740590ab7ad54886d15c"
START = date(2019, 1, 1)
SEQ = ("log_return", "body_atr14", "upper_shadow_atr14", "lower_shadow_atr14",
       "close_ema20_atr14", "log_relative_volume", "foreign_ratio", "trust_ratio",
       "dealer_ratio", "taiex_log_return", "excess_log_return", "true_range_atr14")
TAB = ("momentum20", "momentum60", "momentum120", "clenow90", "vol20", "vol60",
       "high_distance120", "rsi14", "flow5", "flow20", "turnover20", "sma100_distance",
       "taiex_sma120_distance", "taiex_vol20")
LENGTH, HORIZON, EMBARGO = 20, 20, 20
REQUIRED_SEQ = [i for i, name in enumerate(SEQ) if name not in {"foreign_ratio", "trust_ratio", "dealer_ratio"}]
REQUIRED_TAB = [i for i, name in enumerate(TAB) if name not in {"flow5", "flow20"}]


def rolling(values, size, reducer):
    result = np.full(len(values), np.nan)
    if len(values) >= size:
        result[size - 1:] = reducer(sliding_window_view(values, size), axis=-1)
    return result


def lagged(values, size):
    result = np.full(len(values), np.nan)
    if size < len(values):
        result[size:] = values[:-size]
    return result


def smooth(values, size, alpha):
    average = MovingAverage(size, alpha)
    result = np.full(len(values), np.nan)
    for i, value in enumerate(values):
        if not np.isfinite(value):
            average = MovingAverage(size, alpha)
            continue
        current = average.update(float(value))
        if current is not None:
            result[i] = current
    return result


def volatility(returns, days):
    return rolling(returns, days, lambda x, axis: np.std(x, axis=axis, ddof=1)) * np.sqrt(252)


def percentile_rank(values):
    result = np.full_like(values, np.nan, dtype=float)
    valid = np.isfinite(values)
    size = valid.sum()
    if size:
        result[valid] = (rankdata(values[valid]) - 1) / (size - 1) if size > 1 else 0.5
    return result


@dataclass
class Panel:
    calendar: tuple
    symbols: tuple
    sequence_daily: np.ndarray
    tabular: np.ndarray
    adjusted_open: np.ndarray
    close: np.ndarray
    sma100: np.ndarray
    vol20: np.ndarray
    atr20: np.ndarray
    raw_scale: np.ndarray
    tradable: np.ndarray
    taiex: np.ndarray
    taiex_sma120: np.ndarray
    taiex_vol20: np.ndarray
    momentum: np.ndarray

    def eligible_features(self, i):
        if i < LENGTH - 1:
            return np.zeros(len(self.symbols), dtype=bool)
        seq = self.sequence_daily[i - LENGTH + 1:i + 1]
        return (self.tradable[i] & np.isfinite(self.tabular[i][:, REQUIRED_TAB]).all(axis=1)
                & np.isfinite(seq[:, :, REQUIRED_SEQ]).all(axis=(0, 2)))

    def features(self, i, eligible):
        seq = self.sequence_daily[i - LENGTH + 1:i + 1, eligible].transpose(1, 0, 2)
        raw = self.tabular[i, eligible]
        tab = np.column_stack([percentile_rank(column) for column in raw.T])
        return seq, tab


def _instrument(cfg, market, symbol):
    """Causal adjustment identical in direction and timing to the V1 features."""
    n = len(market.calendar)
    prices = np.full((n, 4), np.nan)
    volumes, turnover, scales = np.full((3, n), np.nan)
    flow = np.full((n, 3), np.nan)
    tradable = np.zeros(n, dtype=bool)
    scale, anchor = dec(1), None
    for i, day in enumerate(market.calendar):
        key = day, symbol
        as_of = datetime.combine(day, cfg.signal.decision_time)
        action = market.actions.get(key)
        if action and anchor is not None and (action.announced_at is None or action.announced_at <= as_of):
            scale *= anchor / action.reference
            anchor = action.reference
        bar = market.bars.get(key)
        if bar is None or bar.available_at is None or bar.available_at > as_of:
            continue
        prices[i] = [float(value * scale) for value in (bar.open, bar.high, bar.low, bar.close)]
        anchor = bar.close
        volumes[i], turnover[i], scales[i] = bar.volume, float(bar.turnover), float(scale)
        record = market.flows.get(key)
        if record is not None and record.available_at <= as_of:
            flow[i] = record.foreign, record.trust, record.dealer
        tradable[i] = market.is_tradable(day, symbol) and market.available(as_of, symbol)
    return prices.T, volumes, turnover, flow, scales, tradable


def build_panel(cfg, market) -> Panel:
    cfg.check(market.calendar[0], market.calendar[-1])
    if any(not DEVELOPMENT_START <= day or not cfg.admits_session(day) for day in market.calendar):
        raise ValueError("Panel includes a sealed session")
    taiex = np.full(len(market.calendar), np.nan)
    for i, day in enumerate(market.calendar):
        current = market.index.get(day)
        if current and current[1] <= datetime.combine(day, cfg.signal.decision_time) and current[0] > 0:
            taiex[i] = float(current[0])
    taiex_returns = np.log(taiex / lagged(taiex, 1))
    taiex_sma = rolling(taiex, 120, np.mean)
    taiex_vol = volatility(taiex_returns, 20)
    sequences, tabs, risk = [], [], []
    for symbol in market.symbols:
        (o, h, l, c), volume, turnover, flow, scales, tradable = _instrument(cfg, market, symbol)
        prev = lagged(c, 1)
        log_ret = np.log(c / prev)
        true_range = np.fmax(h - l, np.maximum(abs(h - prev), abs(l - prev)))
        atr14 = smooth(true_range, 14, 1 / 14)
        atr20 = smooth(true_range, 20, 1 / 20)
        ema20 = smooth(c, 20, 2 / 21)
        avg_volume = rolling(volume, 20, np.mean)
        vol20 = volatility(log_ret, 20)
        sma100 = rolling(c, 100, np.mean)
        momentum = clenow_scores(c)
        step = c - prev
        gain = smooth(np.maximum(step, 0), 14, 1 / 14)
        loss = smooth(np.maximum(-step, 0), 14, 1 / 14)
        rsi = np.divide(100 * gain, gain + loss, out=np.full_like(gain, 50), where=gain + loss != 0)
        with np.errstate(divide="ignore", invalid="ignore"):
            sequence = np.column_stack((log_ret, (c - o) / atr14, (h - np.maximum(c, o)) / atr14,
                                        (np.minimum(c, o) - l) / atr14, (c - ema20) / atr14,
                                        np.log(volume / avg_volume), flow / avg_volume[:, None],
                                        taiex_returns, log_ret - taiex_returns, true_range / atr14))
            combined_flow = flow[:, 0] + flow[:, 1]
            tab = np.column_stack((*(c / lagged(c, n) - 1 for n in (20, 60, 120)), momentum,
                                   vol20, volatility(log_ret, 60), c / rolling(h, 120, np.max) - 1,
                                   rsi, rolling(combined_flow, 5, np.sum) / avg_volume,
                                   rolling(combined_flow, 20, np.sum) / avg_volume,
                                   rolling(turnover, 20, np.mean), c / sma100 - 1,
                                   taiex / taiex_sma - 1, taiex_vol))
        sequences.append(sequence)
        tabs.append(tab)
        risk.append((o, c, sma100, vol20, atr20, scales, tradable, momentum))
    o, c, sma, vol, atr, scales, tradable, momentum = np.asarray(risk).transpose(1, 2, 0)
    return Panel(market.calendar, market.symbols, np.stack(sequences, axis=1), np.stack(tabs, axis=1),
                 o, c, sma, vol, atr, scales, tradable.astype(bool), taiex, taiex_sma, taiex_vol, momentum)


def anchor_indices(calendar, stride=5):
    if stride not in (5, 10):
        raise ValueError("Anchor stride must be 5 or 10 exchange sessions")
    origin = next((i for i, day in enumerate(calendar) if day >= START), len(calendar))
    return range(origin % stride, len(calendar), stride)


def walk_forward(calendar, signal_index, target_end_index, y_rank):
    """Return row indices for training, labelled validation and feature-only prediction."""
    folds = []
    for year in range(2019, 2024):
        start = next(i for i, d in enumerate(calendar) if d.year == year)
        end = next((i for i, d in enumerate(calendar) if d.year > year), len(calendar))
        labelled = np.isfinite(y_rank)
        prediction = (signal_index >= start) & (signal_index < end)
        folds.append(dict(year=year, validation_start=str(calendar[start]), validation_end=str(calendar[end - 1]),
                          train=np.flatnonzero(labelled & (target_end_index >= 0)
                                               & (target_end_index < start - EMBARGO)).tolist(),
                          validation=np.flatnonzero(prediction & labelled & (target_end_index < end)).tolist(),
                          predict=np.flatnonzero(prediction).tolist()))
    return folds


def build_dataset(cfg, market, panel, stride=5):
    from portfolio.topk_vol_managed import label_opens

    records = []
    for i in anchor_indices(panel.calendar, stride):
        eligible = panel.eligible_features(i)
        if eligible.sum() < 2:
            continue
        stocks = np.flatnonzero(eligible)
        x_seq, x_tab = panel.features(i, eligible)
        end = i + HORIZON + 1
        raw = np.full(len(stocks), np.nan)
        if end < len(panel.calendar):
            matched = label_opens(cfg, market, panel, i, end, stocks)
            accepted = np.isin(stocks, tuple(matched))
            raw[accepted] = panel.adjusted_open[end, stocks[accepted]] / panel.adjusted_open[i + 1, stocks[accepted]] - 1
        else:
            end = -1
        centered = raw - np.nanmean(raw) if np.isfinite(raw).sum() >= 2 else np.full_like(raw, np.nan)
        records.append((x_seq, x_tab, percentile_rank(centered), centered, raw, stocks,
                        np.full(len(stocks), i), np.full(len(stocks), end), panel.momentum[i, stocks]))
    fields = ("X_seq", "X_tab", "y_rank", "y_excess", "y_return", "symbol_index", "signal_index",
              "target_end_index", "clenow")
    data = {name: np.concatenate(parts) for name, parts in zip(fields, zip(*records), strict=True)}
    for name in ("X_seq", "X_tab", "y_rank", "y_excess", "y_return", "clenow"):
        data[name] = data[name].astype(np.float32)
    data.update(dates=np.asarray(panel.calendar, dtype="datetime64[D]").astype(str), symbols=np.asarray(panel.symbols))
    folds = walk_forward(panel.calendar, data["signal_index"], data["target_end_index"], data["y_rank"])
    return data, folds


def save_bundle(out: Path, data, folds, manifest, stride):
    out.mkdir(parents=True, exist_ok=True)
    bundle = out / "ranking_dev_bundle.npz"
    np.savez_compressed(bundle, **data)
    write_json(out / "folds.json", folds)
    write_json(out / "metadata.json", dict(schema_version=1, snapshot=manifest["snapshot"],
               synthetic=manifest["synthetic"], symbols=data["symbols"].tolist(),
               first_session=str(data["dates"][0]), last_session=str(data["dates"][-1]),
               X_seq=list(SEQ), X_tab=list(TAB), sequence_length=LENGTH, anchor_stride=stride,
               target_horizon=HORIZON, embargo=EMBARGO, rows=len(data["y_rank"]),
               labelled_rows=int(np.isfinite(data["y_rank"]).sum()),
               missing_sequence_by_channel=np.isnan(data["X_seq"]).sum(axis=(0, 1)).tolist(),
               missing_tabular_by_channel=np.isnan(data["X_tab"]).sum(axis=0).tolist(),
               bundle_sha256=sha256(bundle.read_bytes()).hexdigest(),
               folds_sha256=sha256((out / "folds.json").read_bytes()).hexdigest()))


def load_bundle(folder: Path):
    meta = json.loads((folder / "metadata.json").read_bytes())
    bundle, split = folder / "ranking_dev_bundle.npz", folder / "folds.json"
    if (meta["schema_version"] != 1 or meta["snapshot"] != SNAPSHOT or meta["synthetic"]
            or sha256(bundle.read_bytes()).hexdigest() != meta["bundle_sha256"]
            or sha256(split.read_bytes()).hexdigest() != meta["folds_sha256"]):
        raise ValueError("Unexpected ranking bundle provenance or checksum")
    with np.load(bundle, allow_pickle=False) as arrays:
        data = dict(arrays)
    folds = json.loads(split.read_bytes())
    days = tuple(map(date.fromisoformat, data["dates"]))
    signals, targets, stocks = (data[k] for k in ("signal_index", "target_end_index", "symbol_index"))
    n = len(signals)
    expected_targets = np.where(signals + HORIZON + 1 < len(days), signals + HORIZON + 1, -1)
    identifiers = signals * len(data["symbols"]) + stocks
    if (days != tuple(sorted(set(days))) or not DEVELOPMENT_START <= days[0] <= days[-1] < HOLDOUT
            or data["X_seq"].shape != (n, LENGTH, len(SEQ)) or data["X_tab"].shape != (n, len(TAB))
            or data["y_rank"].shape != (n,) or meta["rows"] != n or n == 0
            or np.any(np.diff(identifiers) <= 0) or np.any((stocks < 0) | (stocks >= len(data["symbols"])))
            or np.any((signals < LENGTH - 1) | (signals >= len(days)))
            or not np.array_equal(targets, expected_targets) or np.any((targets == -1) & np.isfinite(data["y_rank"]))
            or folds != walk_forward(days, signals, targets, data["y_rank"])):
        raise ValueError("Ranking dates or folds violate the purge/embargo boundaries")
    return data, folds, meta
