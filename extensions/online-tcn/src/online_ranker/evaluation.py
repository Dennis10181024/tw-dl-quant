"""Evaluate the archived prequential predictions on a shared finite-label cohort."""

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
import numpy as np
import pandas as pd

from models.rankers import daily_ranking, grouped_indices, ranking_summary


def evaluate(data, states, config, out):
    initial = {state["seed"]: state for state in states if state["group"] == "initial"}
    runs = [state for state in states if state["group"] != "initial"]
    reference = runs[0]["rows"]
    evaluated = np.isfinite(data["y_excess"][reference])
    index = reference[evaluated]
    if not len(index):
        raise ValueError("No jointly evaluable rows")
    prediction, daily, summary, training = [], [], [], []
    groups = grouped_indices(data, index)
    for state in runs:
        seed, group = state["seed"], state["group"]
        if not np.array_equal(state["rows"], reference) or not np.isfinite(state["scores"]).all():
            raise ValueError("Prediction coverage mismatch between model runs")
        scores = state["scores"][evaluated]
        metrics = daily_ranking(data, index, scores)
        if len(metrics) != len(groups):
            raise ValueError("Invalid evaluation date or inconsistent number of ranked stocks")
        offset = 0
        for row, day_indices in zip(metrics, groups, strict=True):
            block = scores[offset:offset + len(day_indices)]
            offset += len(day_indices)
            row.update(seed=seed, group=group, year=int(row["date"][:4]), sample_count=len(day_indices))
            if config.k != 8:
                order = np.argsort(block, kind="stable")
                excess = data["y_excess"][day_indices]
                row["spread"] = (float(excess[order[-config.k:]].mean() - excess[order[:config.k]].mean())
                                 if len(order) >= 2 * config.k else None)
        if not any(row["spread"] is not None for row in metrics):
            raise ValueError("Configured TopK/BottomK requires more eligible stocks")
        real = data["target_end_index"][reference]
        end = np.where(real >= 0, data["dates"][real.clip(min=0)], None)
        prediction.append(pd.DataFrame(dict(seed=seed, group=group, row=reference, target_end_index=real,
            target_end_date=end, signal_index=data["signal_index"][reference],
            date=data["dates"][data["signal_index"][reference]], symbol=data["symbols"][data["symbol_index"][reference]],
            score=state["scores"], y_rank=data["y_rank"][reference], y_excess=data["y_excess"][reference],
            y_return=data["y_return"][reference], evaluable=evaluated)))
        online = state["log"]
        pretrain = initial[seed]["log"]
        stats = ranking_summary(metrics)
        summary.append(stats | dict(seed=seed, group=group, k=config.k, half_life=state["half_life"],
            sample_count=len(index), prediction_count=len(reference), spread_dates=sum(m["spread"] is not None for m in metrics),
            initial_train_samples=pretrain[0]["rows"], online_sample_uses=sum(r["rows"] for r in online),
            update_count=len({r["stage"] for r in online}), optimizer_steps=sum(r["steps"] for r in online),
            initial_training_seconds=sum(r["training_seconds"] for r in pretrain),
            online_training_seconds=sum(r["training_seconds"] for r in online), prediction_seconds=state["prediction_seconds"],
            initial_sha256=state["initial_sha256"], final_sha256=state["final_sha256"]))
        training.extend(online)
        daily.extend(metrics)
    training.extend(row for state in initial.values() for row in state["log"])
    daily = pd.DataFrame(daily).sort_values(["seed", "group", "date"])
    daily["rolling_rank_ic"] = daily.groupby(["seed", "group"])["rank_ic"].transform(
        lambda x: x.rolling(config.rolling_anchors, min_periods=config.rolling_anchors).mean())
    annual = daily.groupby(["seed", "group", "year"], as_index=False).agg(rank_ic=("rank_ic", "mean"),
        dates=("rank_ic", "count"), rows=("sample_count", "sum"))
    summary = pd.DataFrame(summary)
    summary.to_csv(out / "results.csv", index=False)
    pd.concat(prediction, ignore_index=True).to_parquet(out / "daily_predictions.parquet", index=False)
    daily.to_csv(out / "daily_metrics.csv", index=False)
    annual.to_csv(out / "yearly_rankic.csv", index=False)
    pd.DataFrame(training).sort_values(["seed", "group", "stage", "epoch"], na_position="first").to_csv(
        out / "training_log.csv", index=False)
    pairs = [("E0", "E1"), ("E1", "E2"), ("E1", "E3"), ("E2", "E3")]
    wide = daily.pivot(index=["seed", "date"], columns="group", values="rank_ic")
    deltas = []
    for base, candidate in pairs:
        difference = (wide[candidate] - wide[base]).dropna()
        for seed, block in difference.groupby(level="seed"):
            deltas.append(dict(seed=seed, base=base, candidate=candidate, dates=len(block), mean_delta=block.mean(),
                               median_delta=block.median(), positive_fraction=(block > 0).mean()))
    pd.DataFrame(deltas).to_csv(out / "paired_rankic.csv", index=False)
    plots(summary, daily, annual, out, config.rolling_anchors)


def plots(summary, daily, annual, out, window):
    figures = out / "figures"
    figures.mkdir(exist_ok=True)
    colors = ["#455568", "#167e88", "#cf6944", "#7461a4"]
    groups = list(summary["group"].unique())
    fig, ax = plt.subplots(figsize=(8, 4.5), layout="constrained")
    averages = summary.groupby("group")["rank_ic"].mean().reindex(groups)
    ax.bar(groups, averages, color=colors, width=0.65)
    for j, group in enumerate(groups):
        ax.scatter([j] * (summary["group"] == group).sum(), summary.loc[summary["group"] == group, "rank_ic"],
                   c="black", s=14, zorder=3)
    ax.axhline(0, color="#666666", lw=0.8)
    ax.set(ylabel="Mean RankIC", title="TCN cross-sectional ranking by update policy")
    fig.savefig(figures / "rankic_comparison.png", dpi=160)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(9, 4.5), layout="constrained")
    years = annual.groupby(["year", "group"])["rank_ic"].mean().unstack().reindex(columns=groups)
    years.plot.bar(ax=ax, color=colors, rot=0)
    ax.axhline(0, color="#666666", lw=0.8)
    ax.set(xlabel="Signal year", ylabel="Mean RankIC", title="RankIC by year and update policy")
    fig.savefig(figures / "yearly_rankic.png", dpi=160)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(10, 4.5), layout="constrained")
    rolling = daily.groupby(["date", "group"])["rolling_rank_ic"].mean().unstack().reindex(columns=groups)
    rolling.index = pd.to_datetime(rolling.index)
    for group, color in zip(groups, colors, strict=True):
        ax.plot(rolling.index, rolling[group], label=group, color=color, lw=1.5)
    ax.axhline(0, color="#666666", lw=0.8)
    ax.set(ylabel="Rolling mean RankIC", title=f"Rolling RankIC over {window} evaluable signal dates")
    ax.legend(ncol=4, frameon=False)
    fig.savefig(figures / "rolling_rankic.png", dpi=160)
    plt.close(fig)
