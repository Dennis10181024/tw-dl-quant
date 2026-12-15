"""Trade-level statistics and reproducible research artifacts."""

from collections import defaultdict
import csv
from dataclasses import asdict
from hashlib import sha256
import io
from math import sqrt
from pathlib import Path
from statistics import mean, stdev

import pyarrow as pa
import pyarrow.parquet as pq

from .engine import AccountDay, Result
from .market import ZERO, dec
from .sources import atomic, write_json


def account_metrics(series, initial):
    returns = [float(value / prior - 1) for prior, value in zip([initial, *series], series) if prior > 0]
    if not returns:
        return {key: None for key in ("cagr", "max_drawdown", "sharpe", "sortino", "calmar")}
    peak, drawdown = initial, 0.0
    for value in series:
        peak = max(peak, value)
        drawdown = min(drawdown, float(value / peak - 1))
    annual = float(series[-1] / initial) ** (252 / len(series)) - 1
    volatility = stdev(returns) if len(returns) > 1 else 0.0
    downside = sqrt(mean(min(r, 0) ** 2 for r in returns))
    return dict(cagr=annual, max_drawdown=drawdown,
                sharpe=mean(returns) / volatility * sqrt(252) if volatility else None,
                sortino=mean(returns) / downside * sqrt(252) if downside else None,
                calmar=annual / -drawdown if drawdown else None)


def metrics(result: Result, initial, *, benchmark=False):
    curve = result.equity
    series = [day.equity for day in curve]
    trades = sorted((t for t in result.trades if t.net_pnl is not None),
                    key=lambda t: (t.exits[-1].session, t.entry.trade_id))
    pnls = [float(t.net_pnl) for t in trades]
    wins, losses = [p for p in pnls if p > 0], [p for p in pnls if p < 0]
    streak = longest = 0
    for pnl in pnls:
        streak = streak + 1 if pnl < 0 else 0
        longest = max(streak, longest)
    monthly, annual = {}, {}
    prior = initial
    for day in curve:
        key = str(day.session)
        monthly[key[:7]] = monthly.get(key[:7], [prior, prior])
        annual[key[:4]] = annual.get(key[:4], [prior, prior])
        monthly[key[:7]][1] = annual[key[:4]][1] = day.equity
        prior = day.equity
    fill_cost = defaultdict(lambda: ZERO)
    for fill in result.fills:
        fill_cost[fill.session] += fill.cost
    total_cost = sum(fill_cost.values(), ZERO)
    report = account_metrics(series, initial)
    report.update(
        trade_count=None if benchmark else len(pnls),
        open_trades=None if benchmark else len(result.trades) - len(pnls),
        win_rate=len(wins) / len(pnls) if pnls else None,
        mean_win=mean(wins) if wins else None,
        mean_loss=mean(losses) if losses else None,
        net_expectancy=mean(pnls) if pnls else None,
        profit_factor=sum(wins) / -sum(losses) if losses else None,
        maximum_loss_streak=None if benchmark else longest,
        mean_holding_sessions=mean(t.sessions for t in trades) if trades else None,
        mean_exposure=mean(float(d.market_value / d.equity) for d in curve if d.equity > 0)
        if curve else None,
        net_total_return=float(series[-1] / initial - 1) if curve else None,
        gross_same_fills_return=float((series[-1] + total_cost) / initial - 1) if curve else None,
        total_cost=float(total_cost),
        closed_gross_pnl=None if benchmark else float(sum((t.gross_pnl for t in trades), ZERO)),
        closed_net_pnl=None if benchmark else sum(pnls),
        worst_planned_risk_overrun=max(
            [0.0, *(-float(t.net_pnl) - float(t.planned_risk) for t in trades)]
        ) if not benchmark else None,
        month_returns={key: float(b / a - 1) for key, (a, b) in monthly.items()},
        year_returns={key: float(b / a - 1) for key, (a, b) in annual.items()},
        stale_sessions=sum(d.stale_positions > 0 for d in curve),
    )
    return report


def benchmark_result(market, start, end, initial):
    days = [d for d in market.calendar if start <= d <= end]
    if not days or any(day not in market.benchmark for day in days):
        raise ValueError("TAIEX total-return index is missing sessions")
    base = market.benchmark[days[0]]
    return Result(equity=[
        AccountDay(day, ZERO, initial * market.benchmark[day] / base, ZERO,
                   initial * market.benchmark[day] / base, 0) for day in days
    ])


def trade_record(t):
    return dict(trade_id=t.entry.trade_id, symbol=t.entry.symbol, signal_at=t.signal.timestamp,
                entry_session=t.entry.session, entry_phase=t.entry.phase, entry=t.entry.price,
                stop=t.initial_stop, tp1=t.first_target, tp2=t.final_target,
                tp1_fraction=t.tp1_fraction, tp2_fraction=1 - t.tp1_fraction,
                trailing_distance=t.trailing_distance, maximum_sessions=t.max_sessions,
                original_shares=t.entry.shares, allocation=t.allocation, remaining_shares=t.remaining,
                planned_risk=t.planned_risk, holding_sessions=t.sessions,
                end_session=t.exits[-1].session if t.exits and not t.remaining else None,
                entry_reason=t.signal.reason, exit_reasons="|".join(f.reason for f in t.exits),
                probability=t.signal.probability, model_version=t.signal.model,
                fees=t.entry.fee + sum(f.fee for f in t.exits),
                tax=sum(f.tax for f in t.exits), slippage=t.entry.impact + sum(f.impact for f in t.exits),
                costs=t.costs, dividends=t.dividends, gross_pnl=t.gross_pnl, net_pnl=t.net_pnl,
                mae=t.mae, mfe=t.mfe, pending=t.pending)


def csv_file(path, fields, rows):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    atomic(path, buffer.getvalue().encode("utf-8-sig"))


TRADE_FIELDS = (
    "trade_id", "symbol", "signal_at", "entry_session", "entry_phase", "entry", "stop", "tp1", "tp2",
    "tp1_fraction", "tp2_fraction", "trailing_distance", "maximum_sessions", "original_shares",
    "allocation", "remaining_shares", "planned_risk", "holding_sessions", "end_session",
    "entry_reason", "exit_reasons", "probability", "model_version", "fees", "tax", "slippage",
    "costs", "dividends", "gross_pnl", "net_pnl", "mae", "mfe", "pending",
)


def write_backtest(path: Path, cfg, manifest, results, start, end, synthetic):
    path.mkdir(parents=True, exist_ok=True)
    config_bytes = cfg.path.read_bytes()
    atomic(path / "settings.toml", config_bytes)
    provenance = dict(manifest, experiment_start=str(start), experiment_end=str(end),
                      settings_sha256=sha256(config_bytes).hexdigest(), synthetic=synthetic)
    write_json(path / "data_version.json", provenance)
    summary = {}
    for mode, result in results.items():
        folder = path / mode
        stats = metrics(result, dec(cfg.risk.initial_cash), benchmark=(mode == "0"))
        summary[mode] = stats
        csv_file(folder / "trades.csv", TRADE_FIELDS, (trade_record(t) for t in result.trades))
        fields = ("trade_id", "symbol", "session", "executed_at", "phase", "side", "shares", "price",
                  "fee", "tax", "impact", "reason", "gross", "cost", "cash_change")
        csv_file(folder / "fills.csv", fields, (
            dict(asdict(f), gross=f.gross, cost=f.cost, cash_change=f.cash_change) for f in result.fills
        ))
        csv_file(folder / "equity_curve.csv", AccountDay.__dataclass_fields__, map(asdict, result.equity))
        csv_file(folder / "events.csv", ("session", "symbol", "reason", "trade_id"), result.events)
        write_json(folder / "metrics.json", stats)
    write_json(path / "metrics.json", summary)

    def cell(value, percent=False):
        if value is None:
            return "—"
        return f"{value:.2%}" if percent else f"{value:,.2f}"

    title = "合成資料執行驗證" if synthetic else "台股開發期基礎策略回測"
    lines = [f"# {title}", "", f"期間 {start} 至 {end}，快照 `{manifest['snapshot']}`。", "",
             f"本次包含 {len(manifest['symbols'])} 檔。所用標的、來源指紋及設定見 `data_version.json`。", "",
             "0 為加權報酬指數，首日收盤歸一化。A 為單一停利與初始停損，B 為分批停利，C 從次一交易日起套用移動停損。"
             "三種策略共用訊號、成本與資金約束。持有期間差異會改變後續可接受的委託。", "",
             "| 版本 | 平倉筆數 | 完整淨勝率 | 每筆淨期望值（元） | 最大回撤 | 累計淨報酬 | 平均曝險 | 成本（元） |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for mode, stats in summary.items():
        count = stats["trade_count"] if stats["trade_count"] is not None else "—"
        lines.append(f"| {mode} | {count} | {cell(stats['win_rate'], True)} | "
                     f"{cell(stats['net_expectancy'])} | {cell(stats['max_drawdown'], True)} | "
                     f"{cell(stats['net_total_return'], True)} | {cell(stats['mean_exposure'], True)} | "
                     f"{cell(stats['total_cost'])} |")
    pair_size = "200 股" if cfg.execution.lot_mode == "odd_lot" else "兩張"
    lines += ["", "逐筆損益合併同一個 trade_id 的所有成交。未平倉交易列入淨值，勝率及期望值只計完整平倉。",
              f"paired_exit_outcomes.csv 另以每個候選固定{pair_size}比較 A／B／C，排除投組的資金競用。",
              "成本前報酬把同一批成交的費用加回淨值，用於觀察成本差異。"
              "Sharpe 與 Sortino 採零無風險利率及 252 日年化。未定義的比率顯示為空值。",
              "跌停封鎖與跳空可能使損失超過風險預算。委託排隊、盤中路徑與可成交量須由更高頻資料驗證。", ""]
    if synthetic:
        lines.append("此處所有行情、法人及帳戶結果均為人工合成，用於驗證流程。")
    else:
        if manifest.get("admission"):
            lines.append(f"完整歷史候選池有 {len(manifest['admission']['excluded'])} 檔因來源品質排除。"
                         "篩選可能造成選擇偏差。已知歷史終止交易事件以公告生效日處理。")
        lines.append("2024 年起封存，尚無樣本外績效。")
    evidence = manifest.get("label_evidence")
    if evidence:
        lines += ["", "## 候選標籤與開發期時間切割", "",
                  f"{evidence['candidates']:,} 筆候選中，{evidence['complete']:,} 筆有完整交易標籤，"
                  f"{evidence['usable']:,} 筆同時具備可用的 20 日特徵。", "",
                  "| 驗證年 | 擴展訓練樣本 | 驗證樣本 |", "|---|---:|---:|"]
        lines.extend(f"| {f['year']} | {f['train']:,} | {f['validation']:,} |" for f in evidence["folds"])
    atomic(path / "backtest_report.md", ("\n".join(lines) + "\n").encode("utf-8-sig"))
    return summary


def write_dataset(path, cfg, manifest, candidates, sequences, outcomes, folds, excursions, synthetic):
    path.mkdir(parents=True, exist_ok=True)
    metadata = {}
    for file, rows in (("candidates", candidates), ("sequences", sequences), ("outcomes", outcomes)):
        target = path / f"{file}.parquet"
        sink = pa.BufferOutputStream()
        pq.write_table(pa.Table.from_pylist(rows), sink)
        payload = sink.getvalue().to_pybytes()
        atomic(target, payload)
        metadata[file] = dict(rows=len(rows), sha256=sha256(payload).hexdigest())
    write_json(path / "folds.json", folds)
    write_json(path / "initial_excursions.json", excursions)
    write_json(path / "manifest.json", dict(
        snapshot=manifest["snapshot"], synthetic=synthetic, tables=metadata,
        development_start=manifest["start"], development_end=manifest["end"],
        cfg_sha256=sha256(cfg.path.read_bytes()).hexdigest(),
        complete_labels=sum(row["label_end"] is not None for row in outcomes),
        complete_label_features=len({row["candidate_id"] for row in outcomes if row["label_end"]}
                                   & {row["candidate_id"] for row in candidates if row["has_features"]}),
    ))
