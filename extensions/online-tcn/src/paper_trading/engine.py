"""One-session SQLite transaction around the shared TWSE portfolio executor."""

from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, datetime
from hashlib import sha256
import json
from math import isfinite
from types import SimpleNamespace

from oos.window import evaluation_config
from paper_trading.store import connect, encoded, insert, now_utc
from portfolio.ranking_audit import with_slippage
from portfolio.topk_vol_managed import ClosePlanner, PortfolioExecutor, Position, TradePlan, V25_RULES
from twquant.engine import Fill, Signal
from twquant.market import ZERO, dec
from twquant.settlement import Settlement


class PaperExecutor(PortfolioExecutor):
    def __init__(self, cfg, market, planned_next):
        super().__init__(cfg, market, V25_RULES)
        self.planned_next = planned_next

    def next_session(self, day):
        return super().next_session(day) or self.planned_next


def fills_from(row):
    row = row.copy()
    for name in ("price", "fee", "tax", "impact"):
        row[name] = dec(row[name])
    row["session"] = date.fromisoformat(row["session"])
    row["executed_at"] = datetime.fromisoformat(row["executed_at"]) if row["executed_at"] else None
    return Fill(**row)


def position_from(row):
    row = row.copy()
    for name in ("initial_stop", "first_target", "final_target", "planned_risk", "stop", "target1", "target2",
                 "atr", "next_stop", "trailing_distance", "tp1_fraction", "allocation", "anchor",
                 "dividends", "mae", "mfe", "risk_unit", "initial_stop_live"):
        row[name] = None if row[name] is None else dec(row[name])
    sig = row["signal"].copy()
    sig["timestamp"] = datetime.fromisoformat(sig["timestamp"])
    for name in ("atr", "turnover", "setup_low"):
        sig[name] = None if sig[name] is None else dec(sig[name])
    row["signal"] = Signal(**sig)
    row["entry"] = fills_from(row["entry"])
    for name in ("exits", "additions"):
        row[name] = [fills_from(item) for item in row[name]]
    row["delivery"] = date.fromisoformat(row["delivery"]) if row["delivery"] else None
    return Position(**row)


def plan_from(row):
    row = row.copy()
    for key in ("signal_date", "planned_execution_date", "execution_date", "last_execution_date"):
        row[key] = date.fromisoformat(row[key]) if row[key] else None
    for key in ("estimated_cost", "target_notional", "actual_cost"):
        row[key] = dec(row[key])
    return TradePlan(**row)


def evidence_hash(market, day):
    def at(table):
        return {s: asdict(v) for s in market.symbols if (v := table.get((day, s))) is not None}

    record = (str(day), at(market.bars), at(market.flows), at(market.actions),
              {s: market.state(day, s) for s in market.symbols}, market.index.get(day), market.benchmark.get(day))
    return sha256(encoded(record).encode()).hexdigest()


def restore(executor, previous):
    state = json.loads(previous)
    executor.previous = date.fromisoformat(state["previous"])
    executor.marks = {s: dec(x) for s, x in state["marks"].items()}
    executor.positions = {s: position_from(p) for s, p in state["positions"].items()}
    executor.result.trades.extend(executor.positions.values())
    executor.orders = {s: plan_from(p) for s, p in state["orders"].items()}
    executor.undated_receivables = dec(state["undated"])
    executor.receivables = [(date.fromisoformat(d), dec(amount)) for d, amount in state["receivables"]]
    t2 = state["settlement"]
    if executor.sessions[executor.previous] != t2["session"]:
        raise ValueError("Earlier exchange sessions differ from the committed paper calendar")
    executor.settlement = Settlement(dec(t2["settled"]),
                                     {int(due): dec(v) for due, v in t2["debits"].items()},
                                     {int(due): dec(v) for due, v in t2["credits"].items()}, t2["session"])
    return state["peaks"], state["scores"]


def state_of(executor, planner):
    return dict(previous=executor.previous, positions={s: asdict(p) for s, p in executor.positions.items()},
                orders={s: asdict(p) for s, p in executor.orders.items()}, marks=executor.marks,
                receivables=executor.receivables, undated=executor.undated_receivables,
                settlement=asdict(executor.settlement), peaks=planner.peaks, scores=planner.previous_scores)


def plan_id(plan):
    return f"{plan.signal_date}/{plan.symbol}/{plan.side}"


def plan_record(plan, executor, stop):
    mark = executor.marks[plan.symbol]
    shares = int(plan.target_notional / mark) // executor.cfg.risk.lot_size * executor.cfg.risk.lot_size
    position = executor.positions.get(plan.symbol)
    risk_shares = position.remaining if plan.side == "exit" and position else shares
    risk = max(ZERO, mark - dec(stop)) * risk_shares if stop is not None else None
    return dict(plan_id=plan_id(plan), symbol=plan.symbol, signal_date=str(plan.signal_date),
                planned_execution_date=str(plan.planned_execution_date) if plan.planned_execution_date else None,
                action_type=plan.side, entry_or_exit_reason=plan.order_reason, planned_entry_price=str(mark),
                model_score=plan.model_score, cross_sectional_rank=plan.cross_sectional_rank,
                target_weight=plan.target_weight, stop_loss_catastrophe=stop, exit_rule=plan.exit_rule,
                max_holding_rule="No fixed timeout; review at each scheduled rebalance",
                planned_capital_ntd=str(plan.target_notional), estimated_max_risk_ntd=str(risk) if risk is not None else None,
                estimated_cost_ntd=str(plan.estimated_cost),
                invalidation_rule="Buy/trim expires after three opens; locked exits defer",
                model_version=plan.model_version, status="queued", created_at=now_utc())


def position_pnl(trade, mark):
    gross_sales = sum((fill.gross for fill in trade.exits), ZERO)
    return trade.remaining * mark + gross_sales + trade.dividends - trade.allocation - sum(
        (fill.cost for fill in trade.exits), ZERO)


def _last(db, table):
    return db.execute(f"SELECT * FROM {table} ORDER BY session DESC LIMIT 1").fetchone()


def run_day(path, cfg, market, panel, day, score, *, rebalance=False, dry_run=False, expected_version=None,
            planned_next=None):
    if not path.is_file():
        raise ValueError("Run paper-init before applying a daily simulation")
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            result = _run_transaction(db, cfg, market, panel, day, score, rebalance, expected_version, planned_next)
            if dry_run:
                db.rollback()
            else:
                db.commit()
        except Exception:
            db.rollback()
            raise
    return result | {"dry_run": dry_run}


def _run_transaction(db, cfg, market, panel, day, score, rebalance, expected_version, planned_next):
    account = db.execute("SELECT * FROM account").fetchone()
    if not account or (expected_version and account["model_version"] != expected_version):
        raise ValueError("Account model is missing or does not match the frozen checkpoint")
    if day not in market.calendar or day < date.fromisoformat(account["first_session"]):
        raise ValueError("Paper session is before account activation or absent from the exchange calendar")
    previous = _last(db, "daily_equity_ledger")
    digest = evidence_hash(market, day)
    if previous and day <= date.fromisoformat(previous["session"]):
        old = db.execute("SELECT snapshot_sha256 FROM daily_equity_ledger WHERE session=?", (str(day),)).fetchone()
        if old and old["snapshot_sha256"] == digest:
            return dict(session=str(day), status="already_recorded", fills=0, plans=0)
        raise ValueError("Past session cannot be replaced or inserted retroactively")
    if previous and evidence_hash(market, date.fromisoformat(previous["session"])) != previous["snapshot_sha256"]:
        raise ValueError("Previously committed market observation has changed")
    if not previous and day != date.fromisoformat(account["first_session"]):
        raise ValueError("First paper session must match the immutable activation date")
    scoped = evaluation_config(cfg, day)
    scoped = replace(with_slippage(scoped, 10), risk=SimpleNamespace(**(
        vars(scoped.risk) | {"initial_cash": dec(account["capital_ntd"])})))
    if planned_next is not None and planned_next <= day:
        raise ValueError("The published next session must follow the paper decision date")
    executor = PaperExecutor(scoped, market, planned_next)
    peaks, scores = restore(executor, _last(db, "executor_state")["payload"]) if previous else ({}, {})
    existing = list(executor.orders.values())
    executor.step(day, [])
    planner = ClosePlanner(executor, panel, account["model_version"], peaks=peaks, scores=scores)
    index = market.calendar.index(day)
    stops = planner.after_close(index, score() if rebalance else {}, rebalance=rebalance)

    for plan in executor.plans:
        insert(db, "trade_plans", plan_record(plan, executor, plan.catastrophe_trailing_stop))
    for plan in (*existing, *executor.plans):
        key = plan_id(plan)
        insert(db, "virtual_orders", dict(event_id=f"{day}/{key}", plan_id=key, session=str(day),
                                           status=plan.status, attempts=plan.attempts,
                                           executed_shares=plan.executed_shares, actual_cost_ntd=str(plan.actual_cost),
                                           created_at=now_utc()))
    for i, fill in enumerate(executor.result.fills):
        match = next((p for p in existing if p.symbol == fill.symbol and p.order_reason == fill.reason), None)
        insert(db, "virtual_fills", dict(fill_id=f"{day}/{i}/{fill.trade_id}", plan_id=plan_id(match) if match else None,
                                         trade_id=fill.trade_id, session=str(day), executed_at=str(fill.executed_at),
                                         symbol=fill.symbol, action_type=fill.side, shares=fill.shares,
                                         price=str(fill.price), fee=str(fill.fee), sell_tax=str(fill.tax),
                                         slippage=str(fill.impact), cash_change=str(fill.cash_change), reason=fill.reason))
    values = {s: position_pnl(t, executor.marks[s]) for s, t in executor.positions.items()}
    realized = sum((t.net_pnl for t in executor.result.trades if t.net_pnl is not None), ZERO)
    book = asdict(executor.result.equity[-1])
    book.pop("stale_positions")
    ledger = {key: str(value) for key, value in book.items()}
    totals = {"realized_pnl": realized}
    for ledger_key, fill_key in (("fees_paid", "fee"), ("sell_tax_paid", "tax"), ("slippage_paid", "impact")):
        totals[ledger_key] = sum((getattr(fill, fill_key) for fill in executor.result.fills), ZERO)
    ledger.update({name: str(value + (dec(previous[name]) if previous else ZERO)) for name, value in totals.items()},
                  unrealized_pnl=str(sum(values.values(), ZERO)), snapshot_sha256=digest, created_at=now_utc())
    insert(db, "daily_equity_ledger", ledger)
    for symbol, trade in executor.positions.items():
        insert(db, "virtual_positions", dict(position_id=f"{day}/{symbol}", session=str(day), symbol=symbol,
                                             trade_id=trade.entry.trade_id, shares=trade.remaining,
                                             locked_shares=trade.locked_shares, mark=str(executor.marks[symbol]),
                                             allocation=str(trade.allocation), unrealized_pnl=str(values[symbol]),
                                             pending_reason=trade.pending, catastrophe_stop=stops.get(symbol)))
    # The first ledger transaction seeds chart history from the observed source.
    # Later transactions append only this session's bars.
    first = index if previous else max(0, index - 239)
    for j in range(first, index + 1):
        session = market.calendar[j]
        for column, symbol in enumerate(market.symbols):
            bar = market.bars.get((session, symbol))
            if bar is None:
                continue
            sma, scale = panel.sma120[j, column], panel.raw_scale[j, column]
            flow = market.flows.get((session, symbol))
            insert(db, "chart_bars", dict(bar_id=f"{session}/{symbol}", session=str(session), symbol=symbol,
                                         open=str(bar.open), high=str(bar.high), low=str(bar.low), close=str(bar.close),
                                         sma120=float(sma / scale) if isfinite(sma) and isfinite(scale) and scale else None,
                                         catastrophe_stop=stops.get(symbol) if session == day else None,
                                         institutional_net=flow.foreign + flow.trust if flow else None))
    insert(db, "executor_state", dict(session=str(day), payload=encoded(state_of(executor, planner))))
    return dict(session=str(day), status="processed", fills=len(executor.result.fills), plans=len(executor.plans),
                equity=ledger["equity"], buying_power=ledger["buying_power"], snapshot_sha256=digest)
