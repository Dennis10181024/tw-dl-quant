"""Initialize or append an audited paper-only session."""

import argparse
import json
from pathlib import Path

from ml_dataset.ranking_dataset import SNAPSHOT
from ml_dataset.ranking_dataset_v25 import build_panel_v25
from oos.evaluation import PRIMARY, PRODUCTION, inference, load_checkpoint, schedule_oos
from oos.window import evaluation_config
from paper_trading.engine import run_day
from paper_trading.forward import latest_completed, published_next, refresh_forward
from paper_trading.store import initialize
from twquant.config import load_config
from twquant.data import read_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("paper-init")
    init.add_argument("--capital", type=int, required=True)
    init.add_argument("--model", choices=[PRIMARY], required=True)
    daily = commands.add_parser("paper-daily")
    daily.add_argument("--dry-run", action="store_true")
    for command in (init, daily):
        command.add_argument("--database", type=Path, default=Path("data/paper_trading.db"))
        command.add_argument("--checkpoint", type=Path, default=PRODUCTION)
    args = parser.parse_args()
    cfg = load_config(Path("configs/phase1.toml"))
    checkpoint = load_checkpoint(args.checkpoint)
    current = latest_completed(cfg)
    if args.command == "paper-init":
        print(json.dumps(initialize(args.database, args.capital, checkpoint, current), ensure_ascii=False))
        return
    development, version = read_snapshot(Path("data/processed") / SNAPSHOT)
    market, revenue, quality = refresh_forward(cfg, current, development, version)
    if quality["quality"]["critical"] or market is None or current not in market.calendar:
        raise SystemExit("Forward source quality gate rejected this session. See data/paper_sources/quality.md.")
    if market.calendar[-1] != current:
        raise SystemExit("The source cache and completed exchange session differ.")
    panel = build_panel_v25(evaluation_config(cfg, current), market, revenue)
    i = len(market.calendar) - 1
    output = run_day(args.database, cfg, market, panel, current, lambda: inference(panel, i, args.checkpoint),
                     rebalance=i in schedule_oos(market.calendar, current), dry_run=args.dry_run,
                     expected_version=checkpoint["version_id"], planned_next=published_next(cfg, current))
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
