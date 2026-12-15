"""Phase 1 entry points."""

import argparse
from collections import Counter
from dataclasses import replace
from datetime import date, time
from hashlib import sha256
import json
import logging
from pathlib import Path
import sys
import csv

from .analytics import benchmark_result, csv_file, write_backtest, write_dataset
from .config import HOLDOUT, execution_config, load_config
from .data import normalize, read_snapshot, save_snapshot
from .engine import run
from .fetch import collect
from .labeling import build_dataset, excursion_summary, matched_exit_comparison, walk_forward
from .market import Bar, dec
from .sources import Client, SourceError
from .strategy import build_features, trend_pullback
from .synthetic import example
from .universe import delistings, load_lifecycle, load_universe, venue_on

LOG = logging.getLogger(__name__)


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="twquant")
    parser.add_argument("--config", type=Path, default=Path("configs/phase1.toml"))
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--universe-config", type=Path, default=Path("configs/universe.yaml"))
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download", help="Download and validate a development snapshot")
    download.add_argument("--start", type=date.fromisoformat)
    download.add_argument("--end", type=date.fromisoformat)
    selection = download.add_mutually_exclusive_group()
    selection.add_argument("--symbols", nargs="+")
    selection.add_argument("--pool", help="Historical formation roster from universe.yaml")
    download.add_argument("--lifecycle", type=Path, help="Bounded TWSE/TPEx listing history CSV")
    download.add_argument("--admit-reviewed", action="store_true",
                          help="Build the source-clean subset and record every blocked symbol")
    download.add_argument("--reviewed", type=Path, action="append",
                          help="Source-annotated events JSON; repeat for independent evidence files")
    download.add_argument("--issuer-notices", type=Path, help="Bounded, cached public MOPS notice extract")
    download.add_argument("--opening-references", type=Path, help="Dated TWSE/TPEx ex-rights auction records")
    download.add_argument("--official-limits", action="store_true")
    refresh = download.add_mutually_exclusive_group()
    refresh.add_argument("--refresh", action="store_true")
    refresh.add_argument("--offline", action="store_true")
    history = commands.add_parser("lifecycle", help="Cache dated official TWSE/TPEx termination records")
    history.add_argument("--start", type=date.fromisoformat)
    history.add_argument("--end", type=date.fromisoformat)
    history.add_argument("--out", type=Path, required=True)
    history.add_argument("--offline", action="store_true")
    backtest = commands.add_parser("backtest", help="Run the A/B/C comparisons on a frozen snapshot")
    backtest.add_argument("--snapshot", type=Path)
    backtest.add_argument("--start", type=date.fromisoformat)
    backtest.add_argument("--end", type=date.fromisoformat)
    backtest.add_argument("--out", type=Path, required=True)
    backtest.add_argument("--lot-mode", choices=("whole_lot", "odd_lot"))
    backtest.add_argument("--odd-bars", type=Path, help="Point-in-time, source-attributed odd-lot OHLCV with first match")
    demo = commands.add_parser("demo", help="Run the pipeline with explicitly synthetic input")
    demo.add_argument("--out", type=Path, default=Path("data/demo"))
    train = commands.add_parser("prepare-training", help="Validate folds and choose PyTorch training device")
    train.add_argument("--dataset", required=True, type=Path)
    train.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    phase18 = commands.add_parser("phase18", help="Audit V1 and evaluate Momentum–VCP on the frozen snapshot")
    phase18.add_argument("--snapshot", type=Path, default=Path("data/processed/740590ab7ad54886d15c"))
    phase18.add_argument("--out", type=Path, default=Path("artifacts/development"))
    phase18.add_argument("--baseline", type=Path, default=Path("artifacts/development"))
    return parser.parse_args(argv)


def download(args, cfg):
    start = args.start or cfg.periods.start
    end = args.end or cfg.periods.development_end
    cfg.check(start, end)
    symbols = tuple(dict.fromkeys(args.symbols or cfg.data.symbols))
    if any(not (len(s) == 4 and s.isascii() and s.isdecimal()) for s in symbols):
        raise ValueError("First-phase downloader expects Taiwanese four-digit ordinary-stock codes")
    options = load_universe(args.universe_config) if args.pool else None
    if options and args.pool not in options["selection"]["pools"]:
        raise ValueError(f"Unknown historical universe pool: {args.pool}")
    lifecycle = load_lifecycle(args.lifecycle, start, end) if args.lifecycle else []
    tables, crosscheck, manifest = collect(
        cfg, args.root, symbols, start, end, refresh=args.refresh, offline=args.offline,
        official_limits=args.official_limits, universe=options, pool=args.pool, lifecycle=lifecycle,
    )
    reviewed = [file.read_bytes() for file in args.reviewed or []]
    manifest.update(settings_sha256=sha256(cfg.path.read_bytes()).hexdigest(),
                    review_sha256=[sha256(payload).hexdigest() for payload in reviewed],
                    synthetic=False, normalization_sha256=sha256(
                        Path(__file__).with_name("data.py").read_bytes()).hexdigest())
    review = {}
    for payload in reviewed:
        evidence = json.loads(payload)
        for key in ("actions", "excluded_actions", "references", "reschedules", "status", "memberships"):
            review.setdefault(key, []).extend(evidence.get(key, []))
    issuer_coverage = set()
    if args.issuer_notices:
        payload = args.issuer_notices.read_bytes()
        official = json.loads(payload)
        review = dict(review or {}, issuer_notices=official["issuer_notices"])
        manifest["issuer_notices_sha256"] = sha256(payload).hexdigest()
        manifest["issuer_notice_index"] = official["issuer_notice_index"]
        issuer_coverage = {(row["market"], row["year"]) for row in official["issuer_notice_index"]
                           if row["source"] == "https://mops.twse.com.tw/mops/api/t146sb10"}
        failures = {row["symbol"] for row in official["issuer_notice_errors"]}
    else:
        failures = set()
    if args.opening_references:
        payload = args.opening_references.read_bytes()
        official = json.loads(payload)
        refs = {}
        for row in official["references"]:
            key = row["date"], row["stock_id"]
            venue = venue_on(manifest.get("universe", {}).get("roster", {}), lifecycle,
                             row["stock_id"], date.fromisoformat(row["date"]))
            if row["market"] == venue:
                if date.fromisoformat(row["date"]) >= HOLDOUT:
                    raise ValueError("Opening reference extract contains a sealed date")
                if key in refs and refs[key] != row:
                    raise ValueError(f"Conflicting exchange references: {key}")
                refs[key] = row
        review = dict(review or {})
        existing = {(row["date"], row["stock_id"]): row for row in review.get("references", [])}
        review["references"] = list((refs | existing).values())
        manifest["opening_references_sha256"] = sha256(payload).hexdigest()
    manifest["lifecycle_sha256"] = sha256(args.lifecycle.read_bytes()).hexdigest() if args.lifecycle else None
    market = normalize(cfg, tables, crosscheck, manifest, review)
    essential = set(manifest["errors"]) - {"limits"}
    for name in sorted(essential):
        if name in {"calendar", "index", "benchmark"}:
            manifest["quality"]["critical"].append(f"Incomplete source requests: {name}")
        else:
            for message in manifest["errors"][name]:
                symbol = message.split(":", 1)[0]
                exchange = manifest.get("universe", {}).get("roster", {}).get(symbol)
                independent = (name == "dividends" and symbol not in failures and all(
                    (exchange, yr) in issuer_coverage for yr in range(start.year, end.year + 1)
                ))
                if not independent:
                    manifest["quality"]["critical"].append(f"{symbol}: incomplete {name} request")
    full_snapshot = None
    if args.admit_reviewed and manifest["quality"]["critical"]:
        if not args.pool:
            raise ValueError("Source-clean subset admission is available only for a named historical pool")
        admitted = set(manifest["symbols"])
        excluded = {}
        for detail in manifest["quality"]["critical"]:
            symbol = detail.split()[0].rstrip(":")
            if symbol in admitted or symbol in excluded:
                admitted.discard(symbol)
                excluded.setdefault(symbol, []).append(detail)
            else:
                # Never filter away calendar, benchmark or unavailable provider tables.
                admitted.clear()
                break
        if admitted:
            full_snapshot = save_snapshot(args.root / "processed", market, manifest)
            manifest["symbols"] = [symbol for symbol in manifest["symbols"] if symbol in admitted]
            manifest["admission"] = dict(input_snapshot=full_snapshot.name, excluded=excluded,
                                         mode="per-symbol source quality before backtest")
            manifest["universe"]["roster"] = {s: m for s, m in manifest["universe"]["roster"].items()
                                              if s in admitted}
            tables = {name: [r for r in rows if str(r.get("stock_id")) in admitted]
                      if name not in {"calendar", "index", "benchmark"} else rows
                      for name, rows in tables.items()}
            market = normalize(cfg, tables, crosscheck, manifest, review)
            manifest["quality"]["issues"].append(
                "Data-quality admission uses full-window auditing. Exclusion may bias the cohort.")
    snapshot = save_snapshot(args.root / "processed", market, manifest)
    print(snapshot)
    print(json.dumps({key: manifest[key] for key in ("counts", "quality")}, ensure_ascii=False, indent=2))
    return 2 if manifest["quality"]["critical"] else 0


def import_odd_bars(path, market):
    bars = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            session = date.fromisoformat(row["session"])
            if session >= HOLDOUT:
                raise ValueError("Odd-lot import includes a sealed day")
            if not row["source"].strip():
                raise ValueError("Odd-lot quotes require exchange/source provenance")
            key = session, row["symbol"]
            if key in bars or key not in market.bars:
                raise ValueError(f"Duplicate odd-lot data or missing regular reference for {key}")
            regular = market.bars[key]
            bars[key] = Bar(
                *(dec(row[name]) for name in ("open", "high", "low", "close")),
                int(row["volume"]), dec(row["turnover"]), regular.reference, regular.limit_exempt,
                exchange_limits=regular.exchange_limits, opening_time=time.fromisoformat(row["first_match"]),
            )
    if not bars:
        raise ValueError("No odd-lot market observations")
    return replace(market, odd_bars=bars)


def experiment(cfg, market, manifest, start, end, out, synthetic):
    cfg.check(start, end)
    if start < market.calendar[0] and start < date.fromisoformat(manifest["start"]):
        raise ValueError("Experiment starts before the snapshot")
    if end > date.fromisoformat(manifest["end"]):
        raise ValueError("Experiment ends after the snapshot")
    features = build_features(cfg, market)
    signals = trend_pullback(cfg, market, features, manifest.get("universe"))
    results = {"0": benchmark_result(market, start, end, dec(cfg.risk.initial_cash))}
    results.update({mode: run(cfg, market, signals, mode, start=start, end=end) for mode in ("A", "B", "C")})
    # Labels include initial training history even when the performance view begins in 2019.
    candidates, sequences, outcomes = build_dataset(
        cfg, market, features, signals, "A", market.calendar[0], end, portfolio=results["A"],
    )
    folds = walk_forward(cfg, market, candidates, outcomes)
    excursion = excursion_summary(outcomes, cfg.periods.initial_end)
    completed = {row["candidate_id"] for row in outcomes if row["label_end"] is not None}
    usable = completed & {row["candidate_id"] for row in candidates if row["has_features"]}
    label_evidence = dict(candidates=len(candidates), complete=len(completed), usable=len(usable),
                          folds=[dict(year=f["year"], train=len(f["train"]), validation=len(f["validation"]))
                                 for f in folds])
    manifest = dict(manifest, label_evidence=label_evidence)
    summary = write_backtest(out, cfg, manifest, results, start, end, synthetic)
    csv_file(out / "paired_exit_outcomes.csv",
             ("candidate_id", "policy", "status", "entry_shares", "net_pnl", "label_end"),
             matched_exit_comparison(cfg, market, signals, start, end))
    write_dataset(out / "dataset", cfg, manifest, candidates, sequences, outcomes, folds, excursion, synthetic)
    print(json.dumps(dict(
        directory=str(out), snapshot=manifest["snapshot"], synthetic=synthetic,
        stocks=len(market.symbols), label_evidence=label_evidence,
        trades={mode: value["trade_count"] for mode, value in summary.items()},
        candidate_status=dict(Counter(row["status"] for row in outcomes)),
    ), ensure_ascii=False))


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    args = parse_args(argv)
    try:
        cfg = load_config(args.config)
        if args.command == "download":
            return download(args, cfg)
        if args.command == "lifecycle":
            start, end = args.start or cfg.periods.start, args.end or cfg.periods.development_end
            cfg.check(start, end)
            client = Client(args.root / "raw", cfg, offline=args.offline)
            rows = list(delistings(client, start, end))
            fields = ("market", "symbol", "event", "effective", "announced_at", "source", "continuity")
            csv_file(args.out, fields, rows)
            print(json.dumps(dict(path=str(args.out), counts=dict(Counter(row["market"] for row in rows)))))
            return 0
        if args.command == "prepare-training":
            from .training import prepare_training
            print(json.dumps(prepare_training(args.dataset, args.device), ensure_ascii=False))
            return 0
        if args.command == "phase18":
            from .phase18 import experiment as phase18_experiment
            cfg = execution_config(cfg, load_universe(args.universe_config), "whole_lot")
            print(json.dumps(phase18_experiment(cfg, args.snapshot, args.out, args.baseline), ensure_ascii=False))
            return 0
        if args.command == "demo":
            market = example(cfg)
            start, end = market.calendar[0], market.calendar[-1]
            recipe = sha256(Path(__file__).with_name("synthetic.py").read_bytes()).hexdigest()
            manifest = dict(snapshot=f"synthetic-{recipe[:12]}", start=str(start), end=str(end),
                            provenance="Deterministic mathematical fixture", recipe_sha256=recipe,
                            symbols=list(market.symbols))
            experiment(cfg, market, manifest, start, end, args.out, True)
        else:
            cfg = execution_config(cfg, load_universe(args.universe_config), args.lot_mode)
            snapshot = args.snapshot
            if snapshot is None:
                root = args.root / "processed"
                snapshot = root / json.loads((root / "latest.json").read_bytes())["snapshot"]
            market, manifest = read_snapshot(snapshot)
            if manifest["quality"]["critical"]:
                raise ValueError(f"Snapshot {snapshot} has unresolved quality blockers. Inspect its manifest.")
            settings = args.universe_config.read_bytes()
            manifest["execution"] = dict(lot_mode=cfg.execution.lot_mode,
                                         min_fee=cfg.cost.minimum_fee, slippage_bps=cfg.cost.slippage_bps,
                                         configuration_sha256=sha256(settings).hexdigest())
            if cfg.execution.lot_mode == "odd_lot":
                if args.odd_bars is None:
                    raise ValueError("Odd-lot simulations require --odd-bars with actual first matches")
                market = import_odd_bars(args.odd_bars, market)
                manifest["execution"]["odd_bars_sha256"] = sha256(args.odd_bars.read_bytes()).hexdigest()
            start = args.start or max(date.fromisoformat(manifest["start"]),
                                      date(cfg.periods.initial_end.year + 1, 1, 1))
            end = args.end or date.fromisoformat(manifest["end"])
            experiment(cfg, market, manifest, start, end, args.out, False)
    except (OSError, SourceError, ValueError) as error:
        LOG.error("%s", error)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
