"""Train and evaluate E0–E3, or run a separate deterministic engineering smoke test."""

import argparse
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import version
import os
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")

import torch

from models.rankers import select_device
from online_ranker.dataset import digest, load, read, smoke_bundle
from online_ranker.evaluation import evaluate
from online_ranker.training import Config, GROUPS, plan, simulation
from twquant.sources import write_json


def source_fingerprint():
    files = sorted([*ROOT.glob("src/**/*.py"), Path(__file__).resolve()])
    hashes = {file.relative_to(ROOT).as_posix(): digest(file) for file in files}
    return sha256("\n".join(f"{name}:{value}" for name, value in hashes.items()).encode()).hexdigest(), hashes


def run(options):
    device = select_device(options.device)
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    config_values = read(options.config) if options.config else {}
    if options.smoke:
        snapshot = smoke_bundle(options.out / "smoke_bundle")
        options.bundle = options.out / "smoke_bundle"
        config = Config(seeds=(17,), initial_epochs=1, end="2019-08-30", k=2,
                        rolling_anchors=8, window=160, days_per_batch=8)
    else:
        snapshot = config_values.pop("snapshot", None)
        if not snapshot or not options.bundle:
            raise ValueError("Pass --bundle and --config with an explicit verified snapshot")
        if "seeds" in config_values:
            config_values["seeds"] = tuple(config_values["seeds"])
        config = Config(**config_values)
    data, dataset, dataset_hash = load(options.bundle, snapshot, synthetic=options.smoke)
    code_hash, source_files = source_fingerprint()
    packages = {p: version(p) for p in ("torch", "numpy", "pandas", "pyarrow", "scipy", "matplotlib", "PyYAML")}
    environment = dict(python=platform.python_version(), platform=platform.platform(), packages=packages,
                       torch_cuda=torch.version.cuda, gpu=torch.cuda.get_device_name(device) if device.type == "cuda" else None,
                       cudnn=torch.backends.cudnn.version(), device=device.type, cpu_threads=torch.get_num_threads(),
                       deterministic_algorithms=torch.are_deterministic_algorithms_enabled())
    if device.type == "cuda":
        matrix = torch.ones((8, 8), device=device, requires_grad=True)
        (matrix @ matrix).sum().backward()
        if not torch.all(matrix.grad == 16).item():
            raise ValueError("CUDA backward test failed")
        torch.cuda.reset_peak_memory_stats(device)
    config_record = asdict(config) | dict(snapshot=snapshot)
    config_record["seeds"] = list(config.seeds)
    identity = dict(dataset_sha256=dataset_hash, code_sha256=code_hash, config=config_record, environment=environment)
    options.out.mkdir(parents=True, exist_ok=True)
    progress_path = options.out / "experiment_manifest.json"
    if progress_path.exists() and read(progress_path)["identity"] != identity:
        raise ValueError("Output folder belongs to a different experiment. Pick a new folder.")
    initial, stages = plan(data, config)
    experiment = dict(identity=identity, status="running", group_half_lives=GROUPS, source_files=source_files,
                      synthetic=options.smoke, initial_max_target_index=int(data["target_end_index"][initial].max()),
                      first_prediction_session=str(data["dates"].min() if not stages else next(
                          (data["dates"][data["signal_index"][s.predict[0]]] for s in stages if len(s.predict)), "")),
                      planned_stages=len(stages), update_cadence_sessions=config.update_interval, embargo_sessions=60,
                      maturity="0 <= target_end_index < update_index; finite rank; predict before update",
                      prediction_cadence="Phase 2.5 anchors every five exchange sessions",
                      optimizer="AdamW fresh online state shared by E1/E2/E3, continued within each group",
                      normalization="per-batch mean of weighted losses divided by update-window mean weight")
    write_json(options.out / "dataset_manifest.json", dataset)
    write_json(options.out / "experiment_config.json", config_record)
    write_json(progress_path, experiment)
    print(f"{device}: {len(initial)} initial samples, {len(stages)} chronological stages", flush=True)
    states = simulation(data, dataset, identity, config, options.out, device, stage_limit=options.stage_limit)
    if any(state.get("next_stage", len(stages)) < len(stages) for state in states):
        return
    evaluate(data, states, config, options.out)
    files = sorted(path for path in options.out.rglob("*") if path.is_file() and path != progress_path
                   and "smoke_bundle" not in path.parts)
    experiment.update(status="completed", outputs={p.relative_to(options.out).as_posix(): digest(p) for p in files},
                      cuda_peak_allocated_bytes=torch.cuda.max_memory_allocated(device) if device.type == "cuda" else None)
    write_json(progress_path, experiment)
    print(f"Completed artifacts: {options.out}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "cuda", "auto"), default="auto")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--stage-limit", type=int, help="Interrupt after this many stages per group for resume testing")
    run(parser.parse_args())
