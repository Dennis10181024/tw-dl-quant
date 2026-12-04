"""Append-only account storage with no mutable historical trade rows."""

from datetime import datetime, timezone
from contextlib import closing
import json
from pathlib import Path
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS model_versions (
    version_id TEXT PRIMARY KEY, model_type TEXT NOT NULL, git_commit TEXT NOT NULL,
    weights_sha256 TEXT NOT NULL CHECK(length(weights_sha256)=64),
    scaler_sha256 TEXT NOT NULL CHECK(length(scaler_sha256)=64), created_at TEXT NOT NULL, notes TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS account (
    id INTEGER PRIMARY KEY CHECK(id=1), capital_ntd TEXT NOT NULL, first_session TEXT NOT NULL,
    model_version TEXT NOT NULL REFERENCES model_versions(version_id), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trade_plans (
    plan_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, signal_date TEXT NOT NULL, planned_execution_date TEXT,
    action_type TEXT NOT NULL CHECK(action_type IN ('buy','trim','exit')), entry_or_exit_reason TEXT NOT NULL,
    planned_entry_price TEXT NOT NULL, model_score REAL, cross_sectional_rank INTEGER, target_weight REAL NOT NULL,
    stop_loss_catastrophe REAL, exit_rule TEXT NOT NULL, max_holding_rule TEXT NOT NULL,
    planned_capital_ntd TEXT NOT NULL, estimated_max_risk_ntd TEXT, estimated_cost_ntd TEXT NOT NULL,
    invalidation_rule TEXT NOT NULL, model_version TEXT NOT NULL REFERENCES model_versions(version_id),
    status TEXT NOT NULL, created_at TEXT NOT NULL,
    CHECK(planned_execution_date IS NULL OR planned_execution_date > signal_date));
CREATE TABLE IF NOT EXISTS virtual_orders (
    event_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES trade_plans(plan_id), session TEXT NOT NULL,
    status TEXT NOT NULL, attempts INTEGER NOT NULL, executed_shares INTEGER NOT NULL,
    actual_cost_ntd TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS virtual_fills (
    fill_id TEXT PRIMARY KEY, plan_id TEXT REFERENCES trade_plans(plan_id), trade_id TEXT NOT NULL,
    session TEXT NOT NULL, executed_at TEXT, symbol TEXT NOT NULL, action_type TEXT NOT NULL,
    shares INTEGER NOT NULL, price TEXT NOT NULL, fee TEXT NOT NULL, sell_tax TEXT NOT NULL,
    slippage TEXT NOT NULL, cash_change TEXT NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS daily_equity_ledger (
    session TEXT PRIMARY KEY, equity TEXT NOT NULL, cash TEXT NOT NULL, settled_cash TEXT NOT NULL,
    buying_power TEXT NOT NULL, pending_debit_t1 TEXT NOT NULL, pending_debit_t2 TEXT NOT NULL,
    pending_credit_t1 TEXT NOT NULL, pending_credit_t2 TEXT NOT NULL, market_value TEXT NOT NULL,
    receivables TEXT NOT NULL, undated_receivables TEXT NOT NULL, realized_pnl TEXT NOT NULL,
    unrealized_pnl TEXT NOT NULL, fees_paid TEXT NOT NULL, sell_tax_paid TEXT NOT NULL,
    slippage_paid TEXT NOT NULL, snapshot_sha256 TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS virtual_positions (
    position_id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES daily_equity_ledger(session),
    symbol TEXT NOT NULL, trade_id TEXT NOT NULL, shares INTEGER NOT NULL, locked_shares INTEGER NOT NULL,
    mark TEXT NOT NULL, allocation TEXT NOT NULL, unrealized_pnl TEXT NOT NULL, pending_reason TEXT,
    catastrophe_stop REAL);
CREATE TABLE IF NOT EXISTS executor_state (
    session TEXT PRIMARY KEY REFERENCES daily_equity_ledger(session), payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chart_bars (
    bar_id TEXT PRIMARY KEY, session TEXT NOT NULL, symbol TEXT NOT NULL,
    open TEXT NOT NULL, high TEXT NOT NULL, low TEXT NOT NULL, close TEXT NOT NULL,
    sma120 REAL, catastrophe_stop REAL, institutional_net INTEGER);
CREATE INDEX IF NOT EXISTS chart_bars_symbol_date ON chart_bars(symbol, session);
CREATE INDEX IF NOT EXISTS virtual_orders_plan_date ON virtual_orders(plan_id, session);
"""
KEYS = dict(model_versions="version_id", account="id", trade_plans="plan_id", virtual_orders="event_id",
            virtual_fills="fill_id", daily_equity_ledger="session", virtual_positions="position_id",
            executor_state="session", chart_bars="bar_id")


def connect(path, *, readonly=False):
    path = Path(path)
    if readonly:
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    else:
        db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA recursive_triggers=ON")
    return db


def create_schema(db):
    db.executescript(SCHEMA)
    for table, key in KEYS.items():
        for event in ("UPDATE", "DELETE"):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_no_{event}
                        BEFORE {event} ON {table} BEGIN
                        SELECT RAISE(ABORT, 'paper history is immutable'); END""")
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_no_replace BEFORE INSERT ON {table}
                    WHEN EXISTS (SELECT 1 FROM {table} WHERE {key}=NEW.{key}) BEGIN
                    SELECT RAISE(ABORT, 'paper history is immutable'); END""")
    for table, key in (("trade_plans", "signal_date"), ("virtual_orders", "session"),
                       ("virtual_fills", "session"), ("daily_equity_ledger", "session")):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_no_backdate BEFORE INSERT ON {table}
                    WHEN NEW.{key} <= (SELECT MAX(session) FROM daily_equity_ledger) BEGIN
                    SELECT RAISE(ABORT, 'paper history cannot be backdated'); END""")


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encoded(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False, default=str)


def insert(db, table, row):
    names = ", ".join(row)
    arguments = ", ".join("?" for _ in row)
    db.execute(f"INSERT INTO {table} ({names}) VALUES ({arguments})", tuple(row.values()))


def initialize(path, capital, model, first_session):
    path = Path(path)
    if capital <= 0:
        raise ValueError("Paper account capital must be positive")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db, db:
        create_schema(db)
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM account").fetchone()
        if old:
            if old["capital_ntd"] == str(capital) and old["model_version"] == model["version_id"]:
                return dict(old)
            raise ValueError("This account is already linked to immutable capital and weights")
        fields = ("version_id", "model_type", "git_commit", "weights_sha256", "scaler_sha256", "created_at", "notes")
        insert(db, "model_versions", {key: model[key] for key in fields})
        account = dict(id=1, capital_ntd=str(capital), first_session=str(first_session),
                       model_version=model["version_id"], created_at=now_utc())
        insert(db, "account", account)
        return account
