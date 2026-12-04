"""Build, train, replay and package the fixed Phase 2.5 experiment."""

import argparse
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data_collector.monthly_revenue import collect, write_quality
from ml_dataset.ranking_dataset_v25 import (
    FILES, SNAPSHOT, build_dataset_v25, build_panel_v25, load_bundle_v25, save_bundle_v25,
)
from twquant.config import load_config
from twquant.data import read_snapshot


ARTIFACTS = ROOT / "artifacts"
BUNDLE = ARTIFACTS / "ml_dataset"
COLAB_SOURCES = (
    "src/models/rankers.py", "src/ml_dataset/ranking_dataset.py", "src/ml_dataset/ranking_dataset_v25.py",
    "src/data_collector/monthly_revenue.py", "src/strategies/__init__.py", "src/strategies/clenow_momentum.py",
    "src/twquant/__init__.py", "src/twquant/config.py", "src/twquant/market.py", "src/twquant/engine.py",
    "src/twquant/settlement.py", "src/twquant/sources.py", "src/twquant/strategy.py",
    "requirements-ranking.txt", "requirements.txt",
)


def pack_colab(bundle=BUNDLE):
    load_bundle_v25(bundle)
    archive = bundle / "ranking_v25_colab_inputs.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
        for name in COLAB_SOURCES:
            package.write(ROOT / name, name)
        for name in FILES:
            package.write(bundle / name, f"artifacts/ml_dataset/{name}")
    print(archive, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("collect", "build", "train", "replay", "pack-colab", "all"))
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="cuda")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--bundle", type=Path, default=BUNDLE)
    options = parser.parse_args()

    if options.action in {"collect", "build", "replay", "all"}:
        market, manifest = read_snapshot(ROOT / "data" / "processed" / SNAPSHOT)
        if (manifest["snapshot"] != SNAPSHOT or manifest["synthetic"] or len(market.symbols) != 44
                or manifest["quality"]["critical"]):
            raise ValueError("Expected the reviewed 44-stock development snapshot")
        cfg = load_config(ROOT / "configs" / "phase1.toml")
        revenue, errors, sources = collect(cfg, market.symbols, ROOT / "data" / "raw",
                                          offline=options.offline or options.action == "replay")
        coverage = write_quality(ARTIFACTS / "verification" / "revenue_data_quality.md",
                                 revenue, errors, sources, market)
        print(f"Revenue {coverage['rows']:,} months, {len(revenue)}/{len(market.symbols)} responses", flush=True)
        if errors:
            raise ValueError("Revenue requests incomplete. Resume collection from the cache.")
        if options.action != "collect":
            panel = build_panel_v25(cfg, market, revenue)
    if options.action in {"build", "all"}:
        data, folds = build_dataset_v25(cfg, market, panel)
        save_bundle_v25(options.bundle, data, folds, manifest, coverage)
        print(f"Saved {len(data['y_rank_60d']):,} rows to {options.bundle}", flush=True)
    if options.action in {"train", "all"}:
        from models.rankers import train_bundle

        train_bundle(options.bundle, options.bundle, options.device, phase25=True)
    if options.action in {"replay", "all"}:
        from portfolio.ranking_audit_v25 import audit_v25

        audit_v25(cfg, market, panel, options.bundle, ARTIFACTS / "development", coverage)
    if options.action in {"pack-colab", "all"}:
        pack_colab(options.bundle)


if __name__ == "__main__":
    main()
