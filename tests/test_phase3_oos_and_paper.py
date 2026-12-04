from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest

from conftest import bar
from dashboard import charts
from dashboard.data import candle_input, paper, research
from ml_dataset.ranking_dataset_v25 import walk_forward_v25
from oos.evaluation import FROZEN, schedule_oos
from oos.window import evaluation_config
from paper_trading.engine import run_day
from paper_trading.store import connect, initialize
from test_ranking_and_portfolio import weekdays
from twquant.engine import Executor
from twquant.market import Market, dec


def test_oos_annual_purge_embargo_boundaries_and_frozen_cadence():
    days = tuple(d for d in weekdays(date(2015, 1, 1), 3200) if d <= date(2026, 12, 3))
    signal = np.arange(len(days))
    end = np.where(signal + 61 < len(days), signal + 61, -1)
    labels = np.where(end >= 0, 0.5, np.nan)
    folds = walk_forward_v25(days, signal, end, labels, years=range(2024, 2027))
    assert [f["year"] for f in folds] == [2024, 2025, 2026]
    for f in folds:
        first = days.index(date.fromisoformat(f["validation_start"]))
        last = days.index(date.fromisoformat(f["validation_end"]))
        train, val, predict = (np.asarray(f[key]) for key in ("train", "validation", "predict"))
        assert train.size and val.size and predict.size
        assert end[train].max() == first - 61
        assert set(train) == set(np.flatnonzero((end >= 0) & (end < first - 60)))
        assert np.all(end[val] == signal[val] + 61) and end[val].max() <= last
        assert np.all((first <= signal[predict]) & (signal[predict] <= last))
    live = schedule_oos(days, days[-1])
    assert all(days[i].year >= 2024 for i in live) and np.all(np.diff(live) == 40)
    origin = next(i for i, day in enumerate(days) if day.year == 2019)
    assert (live[0] - origin) % 40 == 0


def fixture():
    days = weekdays(date(2024, 1, 2), 8)
    prices = (50, 50, 65, 64, 43, 43, 43, 43)
    stocks = ("AA",)
    bars = {(day, "AA"): bar(day, price, price + 1, price - 1, price, price, exempt=True)
            for day, price in zip(days, prices, strict=True)}
    m = Market(days, stocks, bars)
    shape = (len(days), 1)
    panel = SimpleNamespace(calendar=days, symbols=stocks, close=np.asarray(prices).reshape(shape),
                            sma120=np.full(shape, 40.), vol20=np.full(shape, 0.22), atr20=np.ones(shape),
                            raw_scale=np.ones(shape), tradable=np.ones(shape, dtype=bool),
                            taiex=np.full(len(days), 102.), taiex_sma200=np.full(len(days), 100.),
                            taiex_vol20=np.full(len(days), 0.20))
    return m, panel


def version():
    return dict(version_id="fixture-gru", model_type="DL2_v25", git_commit=FROZEN, weights_sha256="a" * 64,
                scaler_sha256="b" * 64, created_at="2024-01-01T13:00:00+00:00", notes="Synthetic fixture")


def test_existing_executors_stay_sealed(cfg):
    m, _ = fixture()
    with pytest.raises(ValueError, match="outside"):
        Executor(cfg, m, "A").step(m.calendar[0], [])
    Executor(evaluation_config(cfg, m.calendar[0]), m, "A").step(m.calendar[0], [])
    with pytest.raises(ValueError, match="outside"):
        Executor(evaluation_config(cfg, m.calendar[0]), m, "A").step(m.calendar[1], [])


def test_paper_trade_plan_schema_immutability_and_dry_run(cfg, tmp_path):
    m, panel = fixture()
    first = m.calendar[0]
    db_path = tmp_path / "paper.db"
    initialize(db_path, 1_000_000, version(), first)
    planned = dict(rebalance=True, expected_version=version()["version_id"])
    preview = run_day(db_path, cfg, m, panel, first, lambda: {"AA": .7}, dry_run=True, **planned)
    assert preview["plans"] == 1 and preview["dry_run"]
    assert paper(db_path)["plans"] == []
    run_day(db_path, cfg, m, panel, first, lambda: {"AA": .7}, **planned)
    repeated = run_day(db_path, cfg, m, panel, first, lambda: pytest.fail("Re-evaluated prior signal"), **planned)
    assert repeated["status"] == "already_recorded"
    run_day(db_path, cfg, m, panel, m.calendar[1], lambda: {})
    with closing(sqlite3.connect(db_path)) as db:
        db.row_factory = sqlite3.Row
        plan = dict(db.execute("SELECT * FROM trade_plans").fetchone())
        fields = {"plan_id", "symbol", "signal_date", "planned_execution_date", "action_type",
                  "entry_or_exit_reason", "planned_entry_price", "model_score", "cross_sectional_rank",
                  "target_weight", "stop_loss_catastrophe", "exit_rule", "max_holding_rule",
                  "planned_capital_ntd", "estimated_max_risk_ntd", "estimated_cost_ntd", "invalidation_rule",
                  "model_version", "status", "created_at"}
        assert set(plan) == fields and all(plan[key] is not None for key in fields)
        assert plan["planned_execution_date"] == str(m.calendar[1])
        assert dec(plan["planned_entry_price"]) == dec(50)
        for sql in ("UPDATE trade_plans SET target_weight=0", "DELETE FROM trade_plans",
                    "INSERT OR REPLACE INTO trade_plans SELECT * FROM trade_plans",
                    "UPDATE virtual_fills SET price='1'", "DELETE FROM virtual_fills",
                    "INSERT OR REPLACE INTO virtual_fills SELECT * FROM virtual_fills"):
            with pytest.raises(sqlite3.IntegrityError, match="paper history"):
                db.execute(sql)


def test_t2_calamity_and_dashboard_figures(cfg, tmp_path):
    m, panel = fixture()
    days = m.calendar
    db_path = tmp_path / "paper.db"
    initialize(db_path, 1_000_000, version(), days[0])
    run_day(db_path, cfg, m, panel, days[0], lambda: {"AA": 1.0}, rebalance=True)
    for day in days[1:7]:
        run_day(db_path, cfg, m, panel, day, lambda: pytest.fail("Unexpected inference"))
    port = paper(db_path)
    ledger = port["ledger"]
    assert dec(ledger[1]["pending_debit_t2"]) > 0
    assert dec(ledger[2]["pending_debit_t1"]) > 0
    assert dec(ledger[3]["pending_debit_t1"]) == dec(ledger[3]["pending_debit_t2"]) == 0
    assert dec(ledger[5]["pending_credit_t2"]) > 0 and dec(ledger[6]["pending_credit_t1"]) > 0
    assert [(f["session"], f["action_type"]) for f in reversed(port["fills"])] == [
        (str(days[1]), "buy"), (str(days[5]), "sell")]
    assert port["fills"][0]["reason"] == "catastrophe_trailing"
    assert dec(port["fills"][0]["sell_tax"]) > 0 and all(dec(r["buying_power"]) >= 0 for r in ledger)
    assert port["plans"][0]["signal_date"] == str(days[4])
    bars, markers = candle_input(db_path, "AA")
    assert len(charts.candle(bars, markers, "AA").data) == 6
    series = {"Test": dict(days=[r["session"] for r in ledger], values=[dec(r["equity"]) / dec(1_000_000) for r in ledger])}
    assert len(charts.equity(series).data) == len(charts.equity(series, drawdown=True).data) == 1
    assert len(charts.costs({str(n): {"A": .1} for n in (10, 20, 30)}, ["A"]).data) == 1
    assert len(charts.rank({"A": {"combined": {"rank_ic": .05, "ic": .03}}}).data) == 2


def test_cannot_append_after_skipping_session_or_use_a_revised_bar(cfg, tmp_path):
    m, panel = fixture()
    db_path = tmp_path / "paper.db"
    initialize(db_path, 1_000_000, version(), m.calendar[0])
    run_day(db_path, cfg, m, panel, m.calendar[0], lambda: {})
    with pytest.raises(ValueError, match="consecutive"):
        run_day(db_path, cfg, m, panel, m.calendar[2], lambda: {})
    changed = m.bars.copy()
    changed[(m.calendar[0], "AA")] = bar(m.calendar[0], 51, 51, 51, 51, 51, exempt=True)
    latest = Market(m.calendar, m.symbols, changed)
    with pytest.raises(ValueError, match="has changed"):
        run_day(db_path, cfg, latest, panel, m.calendar[1], lambda: {})
    with closing(connect(db_path, readonly=True)) as db:
        assert db.execute("SELECT COUNT(*) FROM daily_equity_ledger").fetchone()[0] == 1


def test_dashboard_research_loader_and_streamlit_smoke(tmp_path):
    from streamlit.testing.v1 import AppTest

    assert research("A", tmp_path)["curves"] == {} and paper(tmp_path / "missing")["ledger"] == []
    root = Path(__file__).resolve().parents[1]
    app = AppTest.from_file(str(root / "dashboard/app.py"), default_timeout=30).run()
    assert not app.exception and len(app.tabs) == 3
