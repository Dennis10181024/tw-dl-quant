"""Device selection and a development-only data gate for model consumers."""

from datetime import date
from hashlib import sha256
from importlib import import_module
import json
import logging

import pyarrow.parquet as pq

from .config import HOLDOUT

LOG = logging.getLogger(__name__)


def torch_runtime():
    try:
        return import_module("torch")
    except (ImportError, OSError) as error:
        raise ValueError(f"PyTorch is unavailable: {error}") from error


def tensor_smoke(torch, device):
    if device == "cuda":
        if not torch.cuda.is_available():
            raise ValueError("CUDA device is unavailable to the installed PyTorch wheel")
        capability = torch.cuda.get_device_capability()
        arch = torch.cuda.get_arch_list()
        if capability == (12, 0) and not any(name.startswith("sm_120") for name in arch):
            raise ValueError(f"Blackwell sm_120 is missing from the CUDA wheel ({arch})")
    try:
        left = torch.ones((8, 8), device=device, requires_grad=True)
        right = torch.ones((8, 8), device=device, requires_grad=True)
        product = left @ right
        product.sum().backward()
        if device == "cuda":
            torch.cuda.synchronize()
        for tensor in (product, left.grad, right.grad):
            if not torch.all(tensor == 8).item():
                raise ValueError("Matrix multiply or gradient does not match its analytic value")
    except RuntimeError as error:
        message = str(error)
        if "no kernel image" in message.lower() or "invalid device function" in message.lower():
            raise ValueError(f"CUDA kernel architecture incompatibility (check Blackwell sm_120): {message}") from error
        raise ValueError(f"{device.upper()} matrix multiply/backward failed: {message}") from error


def select_device(request, torch=None):
    if request not in {"auto", "cuda", "cpu"}:
        raise ValueError("Device must be auto, cuda, or cpu")
    torch = torch_runtime() if torch is None else torch
    if request == "cpu":
        return torch.device("cpu")
    try:
        tensor_smoke(torch, "cuda")
    except ValueError as error:
        if request == "cuda":
            raise
        LOG.warning("CUDA smoke failed; using CPU: %s", error)
        return torch.device("cpu")
    return torch.device("cuda")


def prepare_training(dataset, device):
    meta = json.loads((dataset / "manifest.json").read_bytes())
    if (meta["synthetic"] or not meta.get("development_start") or not meta.get("development_end")
            or not date(2015, 1, 1) <= date.fromisoformat(meta["development_start"])
            <= date.fromisoformat(meta["development_end"]) < HOLDOUT):
        raise ValueError("Training requires a real Phase 1.5 pre-holdout dataset")
    folds = json.loads((dataset / "folds.json").read_bytes())
    counts = {fold["year"]: len(fold["validation"]) for fold in folds}
    if (meta["complete_label_features"] < 1500 or set(counts) != set(range(2019, 2024))
            or min(counts.values()) < 150):
        raise ValueError(f"Training gate: {meta['complete_label_features']} completed candidates, "
                         f"validation folds {counts}; minimum is 1500 total and 150 per fold")
    tables = {}
    for name in ("candidates", "sequences", "outcomes"):
        path = dataset / f"{name}.parquet"
        if sha256(path.read_bytes()).hexdigest() != meta["tables"][name]["sha256"]:
            raise ValueError(f"Dataset checksum mismatch: {name}")
        tables[name] = pq.ParquetFile(path).read().to_pylist()
    outcomes = {row["candidate_id"]: row for row in tables["outcomes"] if row["label_end"]}
    allowed = {row["candidate_id"]: row["signal_time"] for row in tables["candidates"] if row["has_features"]}
    if (any(not date(2015, 1, 1) <= row["signal_time"].date() <= row["label_end"].date() < HOLDOUT
            for row in outcomes.values())
            or any(row["candidate_id"] not in allowed or row["as_of"] > allowed[row["candidate_id"]]
                   for row in tables["sequences"])):
        raise ValueError("Training dataset includes a future feature or sealed date")
    for fold in folds:
        year = fold["year"]
        if (set(fold["train"]) & set(fold["validation"])
                or any(key not in allowed or key not in outcomes or outcomes[key]["label_end"].year >= year
                       for key in fold["train"])
                or any(key not in allowed or key not in outcomes or outcomes[key]["signal_time"].year != year
                       or outcomes[key]["label_end"].year != year for key in fold["validation"])):
            raise ValueError(f"Temporal leakage or unavailable labels in fold {year}")
    return dict(snapshot=meta["snapshot"], device=str(select_device(device)),
                usable_candidates=meta["complete_label_features"], validation_folds=counts)
