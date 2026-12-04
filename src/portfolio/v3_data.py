"""Attach verified market inputs without writing to a Phase 1–4 input or artifact."""

from collections import Counter
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from data_collector.v3_macro_etf import CACHE, ETF, ETFBar, FINAL, INTRADAY, SPLITS
from ml_dataset.ranking_dataset import SNAPSHOT, build_panel
from oos.data import verify
from oos.window import evaluation_config
from portfolio.v3_odd_lot_engine import MODELS, scores_by_date
from portfolio.v3_regime import market_states
from twquant.config import load_config
from twquant.data import read_snapshot
from twquant.market import Action, Membership, dec


DEV_START, DEV_END = date(2019, 1, 1), date(2023, 12, 31)
VERIFY_START = date(2024, 1, 1)
PREDICTIONS = (Path("artifacts/ml_dataset/v25_oof_rank_predictions.parquet"),
               Path("data/oos/training/v25_oof_rank_predictions.parquet"))
PATH = Path("artifacts/v3")
STOCK_FRACTIONS = {
    (date(2021, 9, 6), "2881"): (
        dec("1.10"), "https://www.fubon.com/financialholdings/governance/shareholders/"
        "2021_2881_20210611F01_20210511_CH_NOTICE.pdf#page=2",
    ),
    (date(2022, 9, 22), "2881"): (
        dec("1.05"), "https://www.fubon.com/financialholdings/governance/shareholders/"
        "2022_Annual_General_Meeting_Minutes.pdf#page=8",
    ),
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verified_market():
    cfg = load_config(Path("configs/phase1.toml"))
    dev, manifest = read_snapshot(Path("data/processed") / SNAPSHOT)
    if manifest["snapshot"] != SNAPSHOT or manifest["quality"]["critical"] or len(dev.symbols) != 44:
        raise ValueError("The verified 44-stock development snapshot is required")
    full, _, evidence = verify(cfg, dev, manifest, Path("data/oos"), persist=False)
    if full is None or full.calendar[-1] != FINAL or evidence["quality"]["critical"]:
        raise ValueError(f"Phase 3 stock data evidence failed: {evidence['quality']['critical']}")
    return cfg, full


def etf_market(market, rows, *, instruments=ETF):
    bars, actions, status = market.bars.copy(), market.actions.copy(), market.status.copy()
    counts = Counter()
    for key, (ratio, _) in STOCK_FRACTIONS.items():
        if key in actions:
            action = actions[key]
            if action.kind != "stock_dividend" or action.shares_per_old != ratio or action.fractional_price is not None:
                raise ValueError(f"V3 stock distribution overlay must match the frozen action: {key}")
            # Issuer notices establish par value and floor rounding; the remittance date was not established.
            actions[key] = replace(action, fractional_price=dec(10), fractional_round_down=True)
    for row in rows.itertuples(index=False):
        key = row.session, row.symbol
        if row.session not in market.index or row.symbol not in instruments or key in bars:
            raise ValueError(f"ETF row outside the frozen trading calendar or duplicated: {key}")
        bar = ETFBar(*(dec(x) for x in (row.open, row.high, row.low, row.close)),
                     int(row.volume), dec(row.turnover), dec(row.reference),
                     available_at=datetime.combine(row.session, time(18)),
                     exchange_limits=(dec(row.lower), dec(row.upper)))
        bars[key] = bar
        counts[row.symbol] += 1
        if dec(row.dividend):
            actions[key] = Action(row.session, row.symbol, datetime.combine(row.session - timedelta(days=1), time(18)),
                                  bar.reference, dec(row.dividend), row.pay_date)
            counts[row.symbol + "_dividends"] += 1
        if row.split_n != 1 or row.split_d != 1:
            split = SPLITS[row.symbol]
            if (row.session, bar.reference, row.split_n, row.split_d) != (split[1], split[3], *split[4:]):
                raise ValueError(f"Unexpected ETF share split {key}")
            inverse = row.symbol == "00632R"
            announced = date(2024, 12, 10) if inverse else date(2025, 6, 17)
            actions[key] = Action(row.session, row.symbol, datetime.combine(announced, time(18)), bar.reference,
                                  shares_per_old=dec(row.split_n) / dec(row.split_d), delivery_date=row.session,
                                  kind="v3_reverse_split" if inverse else "split", replace_all_shares=True,
                                  fractional_price=dec("22.71") if inverse else None,
                                  fractional_pay_date=date(2024, 12, 20) if inverse else None)
            counts[row.symbol + "_splits"] += 1
    blockers = []
    for symbol in instruments:
        old, resumed, *_ = SPLITS[symbol]
        for day in market.calendar:
            if (day, symbol) not in bars:
                if old < day < resumed:
                    status[day, symbol] = "halt"
                    counts[symbol + "_halts"] += 1
                else:
                    blockers.append(f"{symbol} {day}: official regular-session price missing")
        if counts[symbol + "_splits"] != 1:
            blockers.append(f"{symbol}: split coverage incomplete")
    first = market.calendar[0]
    members = market.memberships + tuple(Membership(s, first, None, datetime.combine(first, time.min))
                                        for s in instruments)
    return replace(market, symbols=market.symbols + instruments, bars=bars, actions=actions, status=status,
                   memberships=members), counts, blockers


def execution_bars(market, rows):
    result, invalid = {}, []
    for row in rows.itertuples(index=False):
        key = row.session, row.symbol
        original = market.bars.get(key)
        if original is None or key in result:
            invalid.append(f"{row.session} {row.symbol}: odd-lot print conflicts with regular calendar/status")
            continue
        try:
            bar = replace(original, open=dec(row.open), high=dec(row.high), low=dec(row.low),
                          close=dec(row.close), volume=int(row.volume), turnover=dec(row.turnover),
                          opening_time=time(9, 10) if row.session >= INTRADAY else time(14, 30))
            lo, hi = bar.bounds(row.session)
            if not lo <= bar.low <= bar.high <= hi:
                raise ValueError(f"odd-lot prices {bar.low}–{bar.high} outside {lo}–{hi}")
            result[key] = bar
        except ValueError as error:
            invalid.append(f"{row.session} {row.symbol}: {error}")
    return result, invalid


def proxy_execution_bars(market):
    """Uniform regular-session price proxies for the coverage-limited sensitivity replay."""
    prices = {}
    for (day, symbol), bar in market.bars.items():
        if day < DEV_START:
            continue
        if day < INTRADAY:
            prices[day, symbol] = replace(bar, open=bar.close, high=bar.close, low=bar.close,
                                          opening_time=time(14, 30))
        else:
            prices[day, symbol] = replace(bar, opening_time=time(9, 10))
    return prices


def rotation_atr(cfg, market):
    panel = build_panel(evaluation_config(cfg, market.calendar[-1]), market)
    with np.errstate(divide="ignore", invalid="ignore"):
        atr = panel.atr20 / panel.raw_scale
    return {day: dict(zip(panel.symbols, values, strict=True)) for day, values in zip(panel.calendar, atr, strict=True)}


def read_scores():
    frames, hashes = [], {}
    metrics = json.loads(Path("artifacts/oos/final_oos_metrics.json").read_bytes())
    expected = (json.loads(Path("artifacts/development/v25_ranking_metrics.json").read_bytes())["protocol"],
                {"bundle": metrics["dataset"], "model_version": "phase25-ranking-v1"})
    for file, checks, lo, hi in zip(PREDICTIONS, expected, (DEV_START, VERIFY_START), (DEV_END, FINAL), strict=True):
        frame = pd.read_parquet(file, columns=["signal_date", "symbol", "fold", *MODELS])
        if not all(lo <= d <= hi and d.year == y for d, y in zip(frame.signal_date, frame.fold, strict=True)):
            raise ValueError(f"Invalid OOF date/fold {file}")
        observed = digest(file)
        metadata = pq.read_schema(file).metadata
        if (metadata.get(b"bundle_sha256") != checks["bundle"]["bundle_sha256"].encode() or
                metadata.get(b"model_version") != checks["model_version"].encode()):
            raise ValueError(f"OOF provenance metadata mismatch: {file}")
        expected_hash = checks.get("predictions_sha256")
        if expected_hash and expected_hash != observed:
            raise ValueError(f"OOF file checksum disagrees with recorded research: {file}")
        hashes[str(file)] = observed
        frames.append(frame)
    return scores_by_date(pd.concat(frames, ignore_index=True)), hashes


def load_inputs():
    cfg, stocks = verified_market()
    market, counts, blockers = etf_market(stocks, pd.read_parquet(CACHE / "etf.parquet"))
    frames = pd.read_parquet(CACHE / "macro.parquet").set_index("session")
    if frames.index.has_duplicates or not set(frames.index) <= set(stocks.calendar):
        raise ValueError("Unexpected duplicate or off-calendar TAIFEX observation")
    macro = frames.to_dict(orient="index")
    states = market_states({day: float(stocks.index[day][0]) for day in stocks.calendar}, macro)
    odd, invalid = execution_bars(market, pd.read_parquet(CACHE / "odd.parquet"))
    return cfg, stocks, market, states, odd, counts, blockers + invalid
