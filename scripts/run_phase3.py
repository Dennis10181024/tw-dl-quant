"""Collect Phase 3 data, verify its evidence, or run the registered experiment."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ml_dataset.ranking_dataset import SNAPSHOT
from oos.collect import FINAL, collect, save_download
from twquant.config import load_config
from twquant.data import read_snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("collect", "verify", "evaluate"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    cfg = load_config(Path("configs/phase1.toml"))
    development, manifest = read_snapshot(Path("data/processed") / SNAPSHOT)
    if manifest["snapshot"] != SNAPSHOT or len(development.symbols) != 44 or manifest["quality"]["critical"]:
        raise ValueError("Phase 3 requires the frozen, verified 44-stock development snapshot")
    folder = Path("data/oos")
    if args.action == "collect":
        tables, errors, sources = collect(cfg, development.symbols, folder / "raw", end=FINAL, offline=args.offline)
        print(save_download(folder, tables, errors, sources, development.symbols, FINAL), flush=True)
        if errors:
            print(f"{len(errors)} source requests unavailable. Resume with the same command.", flush=True)
        return
    from oos.data import verify

    market, revenue, evidence = verify(cfg, development, manifest, folder)
    if args.action == "evaluate":
        from oos.evaluation import evaluate

        evaluate(cfg, market, revenue, evidence, folder)


if __name__ == "__main__":
    main()
