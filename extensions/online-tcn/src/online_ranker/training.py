"""Prequential TCN training with checkpointed, strictly delayed feedback."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import random
from time import perf_counter
from typing import NamedTuple

import numpy as np
import torch
from torch import nn

from ml_dataset.ranking_dataset_v25 import EMBARGO
from models.rankers import (
    TCNRankerNet, _collate, apply_tabular_v25, fit_sequence_scaler, ranking_loss, tabular_v25,
)


GROUPS = {"E0": None, "E1": None, "E2": 60, "E3": 250}


@dataclass(frozen=True)
class Config:
    seeds: tuple[int, ...] = (17, 41, 73)
    initial_epochs: int = 20
    initial_lr: float = 0.001
    online_lr: float = 0.0001
    update_interval: int = 20
    online_epochs: int = 1
    window: int = 500
    days_per_batch: int = 16
    start: str = "2019-01-01"
    end: str = "2023-12-31"
    k: int = 8
    rolling_anchors: int = 26

    def __post_init__(self):
        from datetime import date

        if (not self.seeds or len(set(self.seeds)) != len(self.seeds)
                or any(not isinstance(seed, int) or seed < 0 for seed in self.seeds)
                or min(self.initial_epochs, self.update_interval, self.online_epochs, self.window,
                       self.k, self.rolling_anchors) < 1 or self.days_per_batch < 2
                or not (0 < self.initial_lr < 1 and 0 < self.online_lr < 1)
                or not date(2019, 1, 1) <= date.fromisoformat(self.start) <= date.fromisoformat(self.end) < date(2024, 1, 1)):
            raise ValueError("Invalid online experiment configuration")


class Stage(NamedTuple):
    session: int
    predict: np.ndarray
    train: np.ndarray
    update: bool


def mature(data, cutoff, earliest=0):
    signal, target = data["signal_index"], data["target_end_index"]
    return np.flatnonzero((signal >= earliest) & (signal < cutoff) & (target >= 0) & (target < cutoff)
                          & np.isfinite(data["y_rank"]))


def plan(data, config):
    """Predict the whole interval through its last session, then allow an update."""
    dates, signal = data["dates"], data["signal_index"]
    first, stop = (int(dates.searchsorted(config.start)), int(dates.searchsorted(config.end, side="right")))
    initial = mature(data, first - EMBARGO)
    if first >= stop or not len(initial) or not np.any((signal >= first) & (signal < stop)):
        raise ValueError("No training rows after the initial embargo or no prediction rows")
    stages = []
    for left in range(first, stop, config.update_interval):
        right = min(left + config.update_interval, stop) - 1
        update = right - left + 1 == config.update_interval
        rows = mature(data, right, max(0, right - config.window)) if update else np.empty(0, dtype=np.int64)
        stages.append(Stage(right, np.flatnonzero((signal >= left) & (signal <= right)), rows, update))
    return initial, stages


def decay_weights(dates, update_index, half_life):
    ages = update_index - np.asarray(dates)
    if (ages < 0).any() or (half_life is not None and not half_life > 0):
        raise ValueError("Decay requires past dates and a positive half-life")
    return np.ones_like(ages, dtype=float) if half_life is None else np.exp2(-ages / half_life)


def weighted_loss(daily, batch_weights, population_mean):
    """Use a common mean weight for every mini-batch in the update window."""
    return (daily * batch_weights).mean() / population_mean


def set_seed(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def random_state(device):
    return dict(python=random.getstate(), numpy=np.random.get_state(), torch=torch.get_rng_state(),
                cuda=torch.cuda.get_rng_state(device) if device.type == "cuda" else None)


def restore_rng(state, device):
    random.setstate(state["python"])
    np.random.set_state(state["numpy"])
    torch.set_rng_state(state["torch"])
    if device.type == "cuda":
        torch.cuda.set_rng_state(state["cuda"], device)


def model_digest(model):
    hash_ = sha256()
    for name, parameter in model.state_dict().items():
        hash_.update(name.encode())
        hash_.update(parameter.detach().cpu().contiguous().numpy().tobytes())
    return hash_.hexdigest()


def save_checkpoint(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".pt.tmp")
    with temporary.open("wb") as stream:
        torch.save(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def read_checkpoint(path, identity, seed, group):
    state = torch.load(path, map_location="cpu", weights_only=False)  # Only load this run's trusted checkpoints.
    if state["identity"] != identity or state["seed"] != seed or state["group"] != group:
        raise ValueError(f"Checkpoint is from a different run: {path}")
    return state


def fit_scaler(data, initial):
    mean, std = fit_sequence_scaler(data["X_seq"], initial)
    _, _, tabular = tabular_v25(data, initial)
    return dict(mean=mean.tolist(), std=std.tolist(), tabular=tabular)


class Tensors:
    def __init__(self, data, scaler, device):
        sequence = (data["X_seq"] - np.asarray(scaler["mean"])) / scaler["std"]
        _, tab = apply_tabular_v25(data["X_tab"], scaler["tabular"])
        self.data = data
        self.device = device
        self.seq = torch.as_tensor(np.nan_to_num(sequence, nan=0.0).clip(-12, 12), device=device, dtype=torch.float32)
        self.tab = torch.as_tensor(tab, device=device, dtype=torch.float32)
        self.rank = torch.as_tensor(np.nan_to_num(data["y_rank"], nan=0.0), device=device, dtype=torch.float32)

    def model(self):
        return TCNRankerNet(tabular=self.tab.shape[1]).to(self.device)

    def epoch(self, model, optimizer, rows, weights, batch_size, permutation_seed):
        model.train()
        idx, mask = _collate(self.data, rows, self.device)
        weights = torch.as_tensor(weights, device=self.device, dtype=torch.float32)
        normalizer = weights.mean()
        permutation = np.random.default_rng(permutation_seed).permutation(len(idx))
        order = torch.as_tensor(permutation, device=self.device)
        losses = []
        for batch in order.split(batch_size):
            stocks, valid = idx[batch], mask[batch]
            optimizer.zero_grad(set_to_none=True)
            scores = model(self.seq[stocks].flatten(0, 1), self.tab[stocks].flatten(0, 1)).reshape(stocks.shape)
            daily = ranking_loss(scores, self.rank[stocks], valid, reduction="none")
            loss = weighted_loss(daily, weights[batch], normalizer)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step()
            losses.append(loss.detach() * len(batch))
        value = float(torch.stack(losses).sum() / len(idx))
        if not np.isfinite(value):
            raise ValueError("Non-finite training loss")
        return value, len(losses)

    @torch.inference_mode()
    def predict(self, model, rows):
        model.eval()
        chunks = torch.as_tensor(rows, device=self.device).split(1024)
        scores = torch.cat([model(self.seq[batch], self.tab[batch]) for batch in chunks]).cpu().numpy()
        if not np.isfinite(scores).all():
            raise ValueError("Non-finite predictions")
        return scores


def simulation(data, manifest, identity, config, out, device, *, stage_limit=None):
    """Run all seeds/groups. stage_limit enables an intentional interruption test."""
    initial, stages = plan(data, config)
    scaler = fit_scaler(data, initial)
    tensors = Tensors(data, scaler, device)
    truth = data["target_end_index"]
    initial_days = np.unique(data["signal_index"][initial])
    common = dict(identity=identity, scaler=scaler, config=asdict(config), dataset_manifest=manifest)
    outcomes = []
    for seed in config.seeds:
        folder = out / "checkpoints" / str(seed)
        initial_path = folder / "initial.pt"
        set_seed(seed)
        model = tensors.model()
        optimizer = torch.optim.AdamW(model.parameters(), lr=config.initial_lr, weight_decay=0.01)
        if initial_path.exists():
            base = read_checkpoint(initial_path, identity, seed, "initial")
            model.load_state_dict(base["model"])
            if model_digest(model) != base["initial_sha256"] or base["scaler"] != scaler:
                raise ValueError("Initial parameters or scaler do not match the experiment checkpoint")
            optimizer.load_state_dict(base["optimizer"])
            restore_rng(base["random"], device)
        else:
            base = common | dict(seed=seed, group="initial", epoch=0, log=[])
        for epoch in range(base["epoch"], config.initial_epochs):
            started = perf_counter()
            loss, steps = tensors.epoch(model, optimizer, initial, np.ones(len(initial_days)),
                                        config.days_per_batch, [seed, 0, epoch])
            base["log"].append(dict(seed=seed, group="initial", epoch=epoch + 1, rows=len(initial),
                                    signal_dates=len(initial_days), steps=steps, loss=loss,
                                    training_seconds=perf_counter() - started, latest_target=int(truth[initial].max())))
            base.update(epoch=epoch + 1, model=model.state_dict(), optimizer=optimizer.state_dict(),
                        random=random_state(device), initial_sha256=model_digest(model))
            save_checkpoint(initial_path, base)
        # Reload onto the CPU so online branches share immutable initial tensors.
        base = read_checkpoint(initial_path, identity, seed, "initial")
        outcomes.append(base)
        for group, half_life in GROUPS.items():
            path = folder / f"{group}.pt"
            model = tensors.model()
            optimizer = torch.optim.AdamW(model.parameters(), lr=config.online_lr, weight_decay=0.01)
            if path.exists():
                state = read_checkpoint(path, identity, seed, group)
                if state["initial_sha256"] != base["initial_sha256"] or state["scaler"] != scaler:
                    raise ValueError("Online checkpoint is inconsistent with shared initial training")
                expected = np.concatenate([stage.predict for stage in stages[:state["next_stage"]]])
                if (not 0 < state["next_stage"] <= len(stages) or not np.array_equal(state["rows"], expected)
                        or len(state["scores"]) != len(expected) or not np.isfinite(state["scores"]).all()):
                    raise ValueError("Checkpoint predictions do not match the completed date prefix")
                model.load_state_dict(state["model"])
                optimizer.load_state_dict(state["optimizer"])
                restore_rng(state["random"], device)
            else:
                model.load_state_dict(base["model"])
                restore_rng(base["random"], device)
                state = common | dict(seed=seed, group=group, half_life=half_life, next_stage=0, log=[],
                                      initial_sha256=base["initial_sha256"], rows=np.empty(0, dtype=np.int64),
                                      scores=np.empty(0, dtype=np.float32), prediction_seconds=0.0)
            start = state["next_stage"]
            stop = min(len(stages), stage_limit) if stage_limit is not None else len(stages)
            for number in range(start, stop):
                stage = stages[number]
                started = perf_counter()
                if len(stage.predict):
                    scores = tensors.predict(model, stage.predict)
                    state["rows"] = np.concatenate((state["rows"], stage.predict))
                    state["scores"] = np.concatenate((state["scores"], scores))
                state["prediction_seconds"] += perf_counter() - started
                if group != "E0" and stage.update and len(stage.train):
                    dates = np.unique(data["signal_index"][stage.train])
                    weights = decay_weights(dates, stage.session, half_life)
                    start_update = perf_counter()
                    for epoch in range(config.online_epochs):
                        loss, steps = tensors.epoch(model, optimizer, stage.train, weights, config.days_per_batch,
                                                    [seed, 1, number, epoch])
                        state["log"].append(dict(seed=seed, group=group, epoch=epoch + 1, stage=number,
                            date=str(data["dates"][stage.session]), update_index=stage.session,
                            first_signal=int(dates[0]), last_signal=int(dates[-1]), latest_target=int(truth[stage.train].max()),
                            rows=len(stage.train), signal_dates=len(dates), steps=steps, loss=loss,
                            rows_sha256=sha256(stage.train.astype("<i8", copy=False).tobytes()).hexdigest(),
                            weight_min=float(weights.min()), weight_max=float(weights.max()),
                            training_seconds=perf_counter() - start_update))
                        start_update = perf_counter()
                state.update(next_stage=number + 1, session=stage.session, model=model.state_dict(),
                             optimizer=optimizer.state_dict(), random=random_state(device))
                if number + 1 == len(stages):
                    state["final_sha256"] = model_digest(model)
                save_checkpoint(path, state)
            if state["next_stage"] == len(stages):
                final = model_digest(model)
                if final != state["final_sha256"] or (group == "E0" and final != base["initial_sha256"]):
                    raise ValueError("Final checkpoint parameters fail integrity or freeze checks")
                print(f"seed {seed} {group}: {len(state['rows'])} predictions, "
                      f"{len({r['stage'] for r in state['log']})} updates", flush=True)
            outcomes.append({k: v for k, v in state.items() if k not in ("model", "optimizer", "random")})
    return outcomes
