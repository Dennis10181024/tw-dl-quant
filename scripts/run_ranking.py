"""Build, train and replay the frozen 2015–2023 Taiwan ranking experiment."""

import argparse
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ml_dataset.ranking_dataset import SNAPSHOT, build_dataset, build_panel, load_bundle, save_bundle
from twquant.config import load_config
from twquant.data import read_snapshot


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("action", choices=("build", "train", "replay", "pack-colab", "all"))
    args.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    args.add_argument("--stride", choices=(5, 10), default=5, type=int)
    args.add_argument("--rebalance-days", default=20, type=int)
    args.add_argument("--bundle", type=Path, default=ROOT / "artifacts" / "ml_dataset")
    args.add_argument("--predictions", type=Path, help="OOF parquet next to its training_diagnostics.json")
    args.add_argument("--out", type=Path, default=ROOT / "artifacts" / "development")
    options = args.parse_args()

    if options.action in {"build", "replay", "all"}:
        cfg = load_config(ROOT / "configs" / "phase1.toml")
        market, manifest = read_snapshot(ROOT / "data" / "processed" / SNAPSHOT)
        if (manifest["snapshot"] != SNAPSHOT or manifest["synthetic"] or len(market.symbols) != 44
                or manifest["quality"]["critical"]):
            raise ValueError("Expected the reviewed 44-stock development snapshot")
        panel = build_panel(cfg, market)
    if options.action in {"build", "all"}:
        data, folds = build_dataset(cfg, market, panel, options.stride)
        save_bundle(options.bundle, data, folds, manifest, options.stride)
        print(f"Saved {len(data['y_rank']):,} rows to {options.bundle}", flush=True)
    if options.action in {"train", "all"}:
        from models.rankers import train_bundle

        train_bundle(options.bundle, options.bundle, options.device)
    if options.action in {"replay", "all"}:
        from portfolio.ranking_audit import audit
        from portfolio.topk_vol_managed import Rules

        predictions = options.predictions or options.bundle / "oof_rank_predictions.parquet"
        audit(cfg, market, panel, manifest, options.bundle, predictions, options.out,
              Rules(rebalance_days=options.rebalance_days))
        print(options.out / "v2_ranking_report.md", flush=True)
    if options.action in {"pack-colab", "all"}:
        load_bundle(options.bundle)
        archive = options.bundle / "ranking_colab_inputs.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
            files = ("src/models/rankers.py", "src/ml_dataset/ranking_dataset.py", "src/strategies/clenow_momentum.py",
                     "src/twquant/__init__.py", "src/twquant/config.py", "src/twquant/market.py",
                     "src/twquant/engine.py", "src/twquant/settlement.py", "src/twquant/sources.py",
                     "src/twquant/strategy.py")
            for name in files:
                package.write(ROOT / name, name)
            for name in ("ranking_dev_bundle.npz", "metadata.json", "folds.json"):
                package.write(options.bundle / name, f"artifacts/ml_dataset/{name}")
        print(archive, flush=True)


if __name__ == "__main__":
    main()
