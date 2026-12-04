"""Collect official inputs or reproduce the V3.1 paper ablation."""

import argparse
from datetime import date
from pathlib import Path

from data_collector.v3_macro_etf import ETF, FINAL, collect_etfs, collect_macro, collect_odd
from ml_dataset.ranking_dataset import SNAPSHOT
from oos.collect import load_download
from portfolio.v3_evaluation import run_evaluation
from twquant.data import read_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("collect-etf", "collect-macro", "collect-odd", "evaluate"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if args.action == "evaluate":
        run_evaluation()
    elif args.action == "collect-etf":
        print(len(collect_etfs(offline=args.offline)))
    elif args.action == "collect-macro":
        print(len(collect_macro(offline=args.offline)))
    else:
        development, _ = read_snapshot(Path("data/processed") / SNAPSHOT)
        bundle = load_download(Path("data/oos"))
        sessions = {date.fromisoformat(row["date"]) for row in bundle["tables"]["calendar"]}
        combined = sorted(set(development.calendar) | {day for day in sessions if day <= FINAL})
        print(len(collect_odd(combined, set(development.symbols) | set(ETF), offline=args.offline)))


if __name__ == "__main__":
    main()
