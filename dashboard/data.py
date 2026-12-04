"""Local account and archived research readers."""

from contextlib import closing
import csv
import json
from pathlib import Path

import pyarrow.parquet as pq

from paper_trading.store import connect


ROOT = Path(__file__).resolve().parents[1]


def rows(path):
    if not path.is_file():
        return []
    if path.suffix == ".parquet":
        return pq.read_table(path).to_pylist()
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def read_json(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def paper(db_path):
    empty = dict(model={}, plans=[], positions=[], fills=[], ledger=[], symbols=[])
    if not db_path.is_file():
        return empty
    with closing(connect(db_path, readonly=True)) as db:
        fetch = lambda sql: [dict(row) for row in db.execute(sql)]
        model = fetch("SELECT * FROM model_versions ORDER BY created_at DESC LIMIT 1")
        return dict(model=model[0] if model else {},
                    plans=fetch("""SELECT p.*, COALESCE((SELECT status FROM virtual_orders o WHERE p.plan_id=o.plan_id
                                 ORDER BY session DESC LIMIT 1), p.status) AS latest_status FROM trade_plans p
                                 WHERE p.signal_date=(SELECT MAX(signal_date) FROM trade_plans)
                                 ORDER BY p.cross_sectional_rank IS NULL, p.cross_sectional_rank, p.symbol"""),
                    positions=fetch("""SELECT * FROM virtual_positions
                                     WHERE session=(SELECT MAX(session) FROM daily_equity_ledger) ORDER BY symbol"""),
                    fills=fetch("SELECT * FROM virtual_fills ORDER BY session DESC, fill_id DESC LIMIT 500"),
                    ledger=fetch("SELECT * FROM daily_equity_ledger ORDER BY session"),
                    symbols=[row[0] for row in db.execute("SELECT DISTINCT symbol FROM chart_bars ORDER BY symbol")])


def candle_input(db_path, symbol):
    if not db_path.is_file() or not symbol:
        return [], []
    with closing(connect(db_path, readonly=True)) as db:
        bars = [dict(row) for row in db.execute("""SELECT * FROM chart_bars WHERE symbol=?
                                               ORDER BY session DESC LIMIT 240""", (symbol,))]
        marks = [dict(row) for row in db.execute("SELECT * FROM virtual_fills WHERE symbol=? ORDER BY session", (symbol,))]
    return list(reversed(bars)), marks


def research(track, root=ROOT):
    if track not in {"A", "B"}:
        raise ValueError("Choose one of the whole-lot capital tracks")
    dev = root / "artifacts/development"
    ml = root / "artifacts/ml_dataset"
    original, v2 = read_json(dev / "metrics.json"), read_json(dev / "v2/metrics.json")
    phase2 = read_json(dev / "v2_ranking_metrics.json")
    phase25 = read_json(dev / "v25_ranking_metrics.json")
    final = read_json(root / "artifacts/oos/final_oos_metrics.json")
    capital = 3_000_000 if track == "A" else 10_000_000
    series, compare = {}, []

    def add(label, path, summary, initial=capital):
        curve = rows(path)
        if curve:
            series[label] = dict(days=[str(row["session"]) for row in curve],
                                 values=[float(row["equity"]) / initial for row in curve])
        if summary:
            compare.append(dict(策略=label, 淨報酬=summary.get("net_total_return"), 最大回撤=summary.get("max_drawdown"),
                                Sharpe=summary.get("sharpe"), 年化周轉=summary.get("annualized_turnover"),
                                平均曝險=summary.get("mean_exposure"), 總成本=summary.get("total_cost")))

    if track == "A":
        for mode in ("A", "B", "C"):
            add(f"V1 {mode}", dev / f"{mode}/equity_curve.csv", original.get(mode))
        for mode in ("A2", "B2", "C2"):
            add(f"V2 {mode}", dev / f"v2/{mode}/equity_curve.csv", v2.get(f"V2 {mode}"))
        for name in ("ML1", "DL1", "DL2", "B0", "B1"):
            add(f"Phase 2 {name}", ml / f"replay/{name}/equity.parquet", phase2.get("performance", {}).get(name))
    counterpart = phase25.get("tracks", {}).get(track, {})
    if track == "B":
        add("Phase 2 ML1", ml / f"replay_v25/{track}/Phase2_ML1/equity.parquet",
            counterpart.get("performance", {}).get("Phase2_ML1"))
    final_track = final.get("tracks", {}).get(track, {})
    for stage, base, block in (("Phase 2.5", ml / "replay_v25", counterpart),
                               ("Phase 3", root / "data/oos/replay", final_track)):
        for name, metrics in block.get("performance", {}).items():
            if name != "Phase2_ML1":
                add(f"{stage} {name}", base / track / name.replace(" ", "_") / "equity.parquet", metrics)
    return dict(curves=series, comparisons=compare, phase25=counterpart, final=final_track,
                final_status=final.get("status", "pending"), rank_dev=phase25.get("ranking", {}),
                rank_oos=final.get("ranking", {}))
