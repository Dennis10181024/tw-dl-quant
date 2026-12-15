"""Outcome tables and point-in-time input sequences for candidate trades."""

from datetime import date
from math import ceil

from .config import HOLDOUT
from .engine import Executor
from .strategy import FEATURES


def potential_trade(cfg, market, signal, mode, sessions, end, *, reference_lots=None, policy=None):
    offset = sessions[signal.timestamp.date()] + 1
    executor = Executor(cfg, market, mode, isolated=True, reference_lots=reference_lots, policy=policy)
    for day in market.calendar[offset:]:
        if day > end:
            break
        executor.step(day, [signal] if executor.previous is None else [])
        if not executor.result.trades or not executor.positions:
            break
    result = executor.result
    return (result.trades[0] if result.trades else None,
            result.events[0]["reason"] if result.events else None)


def outcome(trade):
    if trade is None or trade.remaining:
        return None
    last = trade.exits[-1]
    ending = last.executed_at
    invested = -trade.entry.cash_change
    reasons = [fill.reason for fill in trade.exits]
    return dict(entry_time=trade.entry.executed_at, label_end=ending,
                entry_price=float(trade.entry.price), entry_shares=trade.entry.shares,
                cost=float(trade.costs), net_pnl=float(trade.net_pnl), net_return=float(trade.net_pnl / invested),
                mae=float(trade.mae), mfe=float(trade.mfe), exit_reasons=reasons, exit_phase=last.phase,
                meta_label=int(trade.net_pnl > 0))


def build_dataset(cfg, market, features, signals, mode, start, end, *, portfolio=None,
                  policy=None, reference_policy=None, reference_lots=None):
    cfg.check(start, end)
    sessions = {day: n for n, day in enumerate(market.calendar)}
    signal_rows, outcomes, sequences = [], [], []
    trades = {} if portfolio is None else {t.entry.trade_id: t for t in portfolio.trades}
    length = cfg.label.sequence_days
    for day, candidates in sorted(signals.items()):
        if not start <= day <= end:
            continue
        for signal in sorted(candidates, key=lambda s: s.symbol):
            ident = f"{day}-{signal.symbol}"
            trade, reason = potential_trade(cfg, market, signal, mode, sessions, end,
                                            policy=policy, reference_lots=reference_lots)
            reference_mode = reference_policy.mode if reference_policy else "A"
            tb_trade = trade if mode == reference_mode else potential_trade(
                cfg, market, signal, reference_mode, sessions, end,
                policy=reference_policy, reference_lots=reference_lots,
            )[0]
            meta = outcome(trade)
            tb = outcome(tb_trade)
            code = None
            if tb is not None:
                first = tb["exit_reasons"][0]
                code = -1 if first.startswith("stop") else 1 if first == "target" else (
                    0 if first in {"timeout", "stale_exit"} else None
                )
            index = sessions[day] + 1
            window = market.calendar[max(0, index - length):index]
            history = [features.get((d, signal.symbol)) for d in window]
            complete = len(history) == length and all(
                row is not None and row.as_of <= signal.timestamp and all(name in row.values for name in FEATURES)
                for row in history
            )
            signal_rows.append(dict(candidate_id=ident, symbol=signal.symbol, signal_time=signal.timestamp,
                                    feature_start=window[0] if complete else None,
                                    has_features=complete, signal_reason=signal.reason))
            if complete:
                sequences.extend(dict(candidate_id=ident, step=step, as_of=row.as_of,
                                      **{name: row.values[name] for name in FEATURES})
                                 for step, row in enumerate(history))
            actual = outcome(trades.get(ident))
            status = "complete" if meta else "open_at_cutoff" if trade else reason or "no_following_session"
            outcomes.append(dict(candidate_id=ident, signal_time=signal.timestamp, status=status,
                                 entry_time=trade.entry.executed_at if trade else None,
                                 label_end=meta["label_end"] if meta else None,
                                 entry_price=meta["entry_price"] if meta else None,
                                 entry_shares=meta["entry_shares"] if meta else None,
                                 meta_label=meta["meta_label"] if meta else None,
                                 cost=meta["cost"] if meta else None,
                                 net_pnl=meta["net_pnl"] if meta else None,
                                 net_return=meta["net_return"] if meta else None,
                                 mae=meta["mae"] if meta else None, mfe=meta["mfe"] if meta else None,
                                 exit_reasons=meta["exit_reasons"] if meta else None,
                                 exit_phase=meta["exit_phase"] if meta else None,
                                 triple_barrier=code, triple_end=tb["label_end"] if tb else None,
                                 portfolio_net_pnl=actual["net_pnl"] if actual else None))
    return signal_rows, sequences, outcomes


def purged_split(rows, calendar, validation_start, validation_end, embargo, *, use_triple=False):
    if validation_end >= HOLDOUT or validation_start > validation_end or embargo < 0:
        raise ValueError("Validation must be chronological and pre-holdout")
    before = [d for d in calendar if d < validation_start]
    within = [d for d in calendar if validation_start <= d <= validation_end]
    train_ceiling = before[-embargo - 1] if len(before) > embargo else date.min
    first_validation = within[embargo] if len(within) > embargo else date.max
    key = "triple_end" if use_triple else "label_end"
    train, validation = [], []
    for row in rows:
        signal_day = row["signal_time"].date()
        label_end = row.get(key)
        if label_end is None or label_end < row["signal_time"]:
            continue
        if signal_day <= train_ceiling and label_end.date() <= train_ceiling:
            train.append(row["candidate_id"])
        if first_validation <= signal_day <= label_end.date() <= validation_end:
            validation.append(row["candidate_id"])
    return train, validation


def walk_forward(cfg, market, candidates, outcomes):
    complete_features = {row["candidate_id"] for row in candidates if row["has_features"]}
    usable = [row for row in outcomes if row["candidate_id"] in complete_features]
    folds = []
    for year in range(cfg.periods.initial_end.year + 1, cfg.periods.development_end.year + 1):
        start, end = date(year, 1, 1), min(date(year, 12, 31), cfg.periods.development_end)
        train, validation = purged_split(usable, market.calendar, start, end, cfg.label.embargo_sessions)
        tb_train, tb_validation = purged_split(
            usable, market.calendar, start, end, cfg.label.embargo_sessions, use_triple=True,
        )
        folds.append(dict(year=year, train=train, validation=validation,
                          triple_train=tb_train, triple_validation=tb_validation))
    return folds


def excursion_summary(reference_outcomes, train_end):
    """Describe fixed Exit A excursions using only closed initial-training labels."""
    samples = [row for row in reference_outcomes if row["label_end"]
               and row["label_end"].date() <= train_end]

    def quantiles(name):
        values = sorted(row[name] for row in samples)
        return {str(p): values[max(0, ceil(p * len(values)) - 1)] if values else None
                for p in (0.25, 0.5, 0.75, 0.9)}

    return dict(source="Fixed Exit A; all completed reference trades irrespective of outcome",
                count=len(samples), mae=quantiles("mae"), mfe=quantiles("mfe"),
                train_end=str(train_end))


def matched_exit_comparison(cfg, market, signals, start, end):
    sessions = {day: n for n, day in enumerate(market.calendar)}
    for day, candidates in sorted(signals.items()):
        if not start <= day <= end:
            continue
        for signal in sorted(candidates, key=lambda item: item.symbol):
            ident = f"{day}-{signal.symbol}"
            for policy in ("A", "B", "C"):
                trade, reason = potential_trade(
                    cfg, market, signal, policy, sessions, end, reference_lots=2,
                )
                result = outcome(trade)
                state = "complete" if result else "open_at_cutoff" if trade else reason or "no_following_session"
                yield dict(candidate_id=ident, policy=policy, status=state,
                           entry_shares=trade.entry.shares if trade else None,
                           net_pnl=result["net_pnl"] if result else None,
                           label_end=result["label_end"] if result else None)
