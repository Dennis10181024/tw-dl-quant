"""Phase 1 entry points."""

import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
import json
import logging
from pathlib import Path
import sys

from .analytics import benchmark_result, csv_file, write_backtest, write_dataset
from .config import load_config
from .data import normalize, read_snapshot, save_snapshot
from .engine import run
from .fetch import collect
from .labeling import build_dataset, excursion_summary, matched_exit_comparison, walk_forward
from .market import dec
from .sources import SourceError
from .strategy import build_features, trend_pullback
from .synthetic import example

LOG = logging.getLogger(__name__)


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="twquant")
    parser.add_argument("--config", type=Path, default=Path("configs/phase1.toml"))
    parser.add_argument("--root", type=Path, default=Path("data"))
    commands = parser.add_subparsers(dest="command", required=True)
    download = commands.add_parser("download", help="Download and validate a development snapshot")
    download.add_argument("--start", type=date.fromisoformat)
    download.add_argument("--end", type=date.fromisoformat)
    download.add_argument("--symbols", nargs="+")
    download.add_argument("--reviewed", type=Path, help="Source-annotated events/membership JSON")
    download.add_argument("--official-limits", action="store_true")
    refresh = download.add_mutually_exclusive_group()
    refresh.add_argument("--refresh", action="store_true")
    refresh.add_argument("--offline", action="store_true")
    backtest = commands.add_parser("backtest", help="Run the A/B/C comparisons on a frozen snapshot")
    backtest.add_argument("--snapshot", type=Path)
    backtest.add_argument("--start", type=date.fromisoformat)
    backtest.add_argument("--end", type=date.fromisoformat)
    backtest.add_argument("--out", type=Path, required=True)
    demo = commands.add_parser("demo", help="Run the pipeline with explicitly synthetic input")
    demo.add_argument("--out", type=Path, default=Path("data/demo"))
    return parser.parse_args(argv)


def download(args, cfg):
    start = args.start or cfg.periods.start
    end = args.end or cfg.periods.development_end
    symbols = tuple(dict.fromkeys(args.symbols or cfg.data.symbols))
    if any(not (len(s) == 4 and s.isascii() and s.isdecimal()) for s in symbols):
        raise ValueError("First-phase downloader expects Taiwanese four-digit ordinary-stock codes")
    tables, crosscheck, manifest = collect(
        cfg, args.root, symbols, start, end, refresh=args.refresh, offline=args.offline,
        official_limits=args.official_limits,
    )
    reviewed = args.reviewed.read_bytes() if args.reviewed else None
    manifest.update(settings_sha256=sha256(cfg.path.read_bytes()).hexdigest(),
                    review_sha256=sha256(reviewed).hexdigest() if reviewed else None,
                    synthetic=False, normalization_sha256=sha256(
                        Path(__file__).with_name("data.py").read_bytes()).hexdigest())
    market = normalize(cfg, tables, crosscheck, manifest, json.loads(reviewed) if reviewed else None)
    essential = set(manifest["errors"]) - {"limits"}
    manifest["quality"]["critical"].extend(f"Incomplete source requests: {name}" for name in sorted(essential))
    snapshot = save_snapshot(args.root / "processed", market, manifest)
    print(snapshot)
    print(json.dumps({key: manifest[key] for key in ("counts", "quality")}, ensure_ascii=False, indent=2))
    return 2 if manifest["quality"]["critical"] else 0


def experiment(cfg, market, manifest, start, end, out, synthetic):
    cfg.check(start, end)
    if start < market.calendar[0] and start < date.fromisoformat(manifest["start"]):
        raise ValueError("Experiment starts before the snapshot")
    if end > date.fromisoformat(manifest["end"]):
        raise ValueError("Experiment ends after the snapshot")
    features = build_features(cfg, market)
    signals = trend_pullback(cfg, market, features)
    results = {"0": benchmark_result(market, start, end, dec(cfg.risk.initial_cash))}
    results.update({mode: run(cfg, market, signals, mode, start=start, end=end) for mode in ("A", "B", "C")})
    summary = write_backtest(out, cfg, manifest, results, start, end, synthetic)
    csv_file(out / "paired_exit_outcomes.csv",
             ("candidate_id", "policy", "status", "entry_shares", "net_pnl", "label_end"),
             matched_exit_comparison(cfg, market, signals, start, end))
    # Labels include initial training history even when the performance view begins in 2019.
    candidates, sequences, outcomes = build_dataset(
        cfg, market, features, signals, "A", market.calendar[0], end, portfolio=results["A"],
    )
    folds = walk_forward(cfg, market, candidates, outcomes)
    excursion = excursion_summary(outcomes, cfg.periods.initial_end)
    write_dataset(out / "dataset", cfg, manifest, candidates, sequences, outcomes, folds, excursion, synthetic)
    print(json.dumps(dict(
        directory=str(out), snapshot=manifest["snapshot"], synthetic=synthetic,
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
        if args.command == "demo":
            market = example(cfg)
            start, end = market.calendar[0], market.calendar[-1]
            recipe = sha256(Path(__file__).with_name("synthetic.py").read_bytes()).hexdigest()
            manifest = dict(snapshot=f"synthetic-{recipe[:12]}", start=str(start), end=str(end),
                            provenance="Deterministic mathematical fixture", recipe_sha256=recipe,
                            symbols=list(market.symbols))
            experiment(cfg, market, manifest, start, end, args.out, True)
        else:
            if cfg.risk.lot_size != 1000:
                raise ValueError("Real ordinary-stock simulation requires 1000-share lots")
            snapshot = args.snapshot
            if snapshot is None:
                root = args.root / "processed"
                snapshot = root / json.loads((root / "latest.json").read_bytes())["snapshot"]
            market, manifest = read_snapshot(snapshot)
            if manifest["quality"]["critical"]:
                raise ValueError(f"Snapshot {snapshot} has unresolved quality blockers. Inspect its manifest.")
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
