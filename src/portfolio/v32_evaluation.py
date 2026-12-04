"""Frozen Dev-selected V3.2 comparisons and auditable execution assumptions."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, datetime
import json
from statistics import median

import numpy as np
import pandas as pd

from data_collector.v3_macro_etf import CACHE, INTRADAY, odd_rows
from data_collector.v32_universe import ARTIFACTS, DEV_END, FINAL, ROOT, load_json, merge_accepted
from ml_dataset.ranking_dataset import _instrument, lagged, rolling, smooth
from ml_dataset.ranking_dataset_v32 import load_bundle_v32, sha_file
from models.train_v32 import BLEND, MODELS, RULE, require_universe
from portfolio.ranking_audit import _evidence, audit_metrics, equal_weight_buy_hold
from portfolio.v3_data import etf_market, execution_bars, proxy_execution_bars, verified_market
from portfolio.v3_evaluation import buy_hold, num, pct, table, write_markdown
from portfolio.v3_odd_lot_engine import OddLotExecutor
from portfolio.v32_portfolio import (
    CORE, ENSEMBLE, MODES, cathay_config, replay, scheduled_rebalance, slow_bear, time_to_recovery,
)
from twquant.analytics import benchmark_result
from twquant.market import ZERO, dec
from twquant.sources import write_json


PERIODS = {"Dev (2019–2023)": (date(2019, 1, 1), DEV_END),
           "Semi-OOS (2024–2026-12-03)": (date(2024, 1, 1), FINAL)}
PURE = "New-Stocks-Only Pure OOS (2024–2026)"
CAPITALS, SLIPPAGE = (10_000, 500_000), (15, 25, 35)
RANDOM_SEEDS = tuple(range(100))
ETF_BENCHMARK = "0050 Buy-and-Hold"
B1 = "B1_Expanded"
SECTOR_URLS = {"TWSE": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
               "TPEx": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"}
SECTOR_FIELDS = {"TWSE": ("公司代號", "產業別"), "TPEx": ("SecuritiesCompanyCode", "SecuritiesIndustryCode")}


def stock_input():
    cfg, base = verified_market()
    return cfg, merge_accepted(base, load_json(ROOT / "universe_checkpoint.json", {}))


def market_with_core(stocks):
    rows = pd.read_parquet(CACHE / "etf.parquet", filters=[("symbol", "=", CORE)])
    market, _, blockers = etf_market(stocks, rows, instruments=(CORE,))
    if blockers:
        raise ValueError(f"0050 price and action quality found {len(blockers)} blockers")
    return market


def market_inputs(cfg, stocks):
    states = slow_bear({d: float(stocks.index[d][0]) if d in stocks.index
                        and stocks.index[d][1] <= datetime.combine(d, cfg.signal.decision_time) else float("nan")
                        for d in stocks.calendar})
    above, atr = defaultdict(set), defaultdict(dict)
    for symbol in stocks.symbols:
        (_, high, low, close), _, _, _, scale, _ = _instrument(cfg, stocks, symbol)
        average = rolling(close, 120, np.mean)
        for index in np.flatnonzero(close > average):
            above[stocks.calendar[index]].add(symbol)
        prior = lagged(close, 1)
        true_range = np.fmax(high - low, np.maximum(abs(high - prior), abs(low - prior)))
        with np.errstate(divide="ignore", invalid="ignore"):
            raw_atr = smooth(true_range, 20, 1 / 20) / scale
        for day, value in zip(stocks.calendar, raw_atr, strict=True):
            atr[day][symbol] = value
    return states, atr, above


def verified_archive(market, start, end):
    frame, coverage = [], Counter()
    for day in market.calendar:
        if not start <= day <= end:
            continue
        for venue in ("TWSE", "TPEx"):
            key = f"{venue}/{day}"
            path = CACHE / "source" / f"odd-{venue}-{day}.json"
            coverage[venue + "_expected"] += 1
            if not path.is_file():
                continue
            try:
                frame.extend(odd_rows(path.read_bytes(), day, venue, market.symbols))
            except (TypeError, ValueError, KeyError) as error:
                print(f"Odd-lot archive {key}: {error}", flush=True)
                continue
            coverage[venue + "_replies"] += 1
    prices, rejected = execution_bars(market, pd.DataFrame(frame))
    return prices, dict(coverage) | {"price_rows": len(prices), "rejected_rows": len(rejected),
                                     "rejected_examples": rejected[:10]}


def authenticated_scores(folder, meta, name):
    models = folder / "models"
    training = json.loads((models / "training.json").read_bytes())
    path = models / f"{name}.parquet"
    if (training["bundle_sha256"] != meta["bundle_sha256"] or training["folds_sha256"] != meta["folds_sha256"]
            or sha_file(path) != training["outputs"][name]):
        raise ValueError(f"V3.2 {name} scores do not match the verified bundle")
    frame = pd.read_parquet(path)
    if frame.duplicated(["signal_date", "symbol"]).any() or not set(frame.symbol).issubset(meta["symbols"]):
        raise ValueError(f"Invalid V3.2 {name} symbol/date keys")
    return frame, training


def daily_scores(frame, name):
    return {day: dict(zip(group.symbol, group[name], strict=True))
            for day, group in frame.groupby("signal_date", sort=True)}


def random_scores(scores, seed):
    rng = np.random.default_rng(seed)
    return {day: {symbol: value for symbol, value in zip(sorted(values), rng.random(len(values)), strict=True)}
            for day, values in sorted(scores.items())}


def read_sectors():
    sectors, sources = {CORE: "ETF 0050"}, {}
    for venue, url in SECTOR_URLS.items():
        path = ROOT / "sector" / f"{venue}.json"
        if path.is_file():
            sources[venue] = dict(url=url, sha256=sha_file(path))
            identifier, industry = SECTOR_FIELDS[venue]
            for row in json.loads(path.read_bytes()):
                symbol, code = row.get(identifier), row.get(industry)
                if symbol and code:
                    sectors[str(symbol)] = f"產業代碼 {str(code).zfill(2)}"
    return sectors, sources


def concentration(executor, capital, sectors):
    by_symbol, by_sector = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for trade in executor.result.trades:
        symbol = trade.entry.symbol
        remaining = trade.remaining * executor.marks[symbol] if trade.remaining else ZERO
        pnl = sum((fill.cash_change for fill in [trade.entry, *trade.additions, *trade.exits]),
                  trade.dividends + remaining)
        by_symbol[symbol] += pnl
        by_sector[sectors.get(symbol, "未分類")] += pnl
    if abs(sum(by_symbol.values(), ZERO) - executor.result.equity[-1].equity + capital) > dec(".01"):
        raise ValueError("V3.2 trades do not reconcile to ending NAV")
    stocks = {s: pnl for s, pnl in by_symbol.items() if s != CORE}
    positive = sum((max(ZERO, pnl) for pnl in stocks.values()), ZERO)
    top = sorted(stocks.items(), key=lambda pair: (-pair[1], pair[0]))[:10]
    return dict(top10=[dict(symbol=s, pnl=float(pnl), sector=sectors.get(s, "未分類")) for s, pnl in top],
                sector_pnl={s: float(pnl) for s, pnl in sorted(by_sector.items(), key=lambda pair: -pair[1])},
                top10_positive_share=float(sum(max(ZERO, pnl) for _, pnl in top) / positive) if positive else None,
                core_pnl=float(by_symbol.get(CORE, ZERO)), stock_pnl={s: float(pnl) for s, pnl in sorted(stocks.items())})


def measure(result, capital, name, turnover=None):
    metrics = audit_metrics(result, dec(capital), name, turnover)
    return metrics | {"recovery": time_to_recovery(result.equity), "cost_fraction": metrics["total_cost"] / capital}


def equal_weight_cathay(cfg, market, prices, days, *, anchor):
    executor = OddLotExecutor(cfg, market, prices, mode=B1)
    executor.stock_slots = len(market.symbols)
    for i, day in enumerate(days):
        executor.step(day, [])
        index = executor.sessions[day]
        for symbol in tuple(executor.targets):
            if index >= executor.pending_deadlines[symbol]:
                executor._complete_target(symbol)
        if i and not scheduled_rebalance(index, anchor):
            continue
        as_of = datetime.combine(day, cfg.signal.decision_time)
        eligible = [s for s in market.symbols if s in executor.marks and market.available(as_of, s)]
        if not eligible:
            continue
        budget = executor.result.equity[-1].equity / len(eligible)
        for symbol in eligible:
            executor._target(day, symbol, budget, "equal_weight_target")
        for symbol in set(executor.positions) - set(eligible):
            executor._exit(day, symbol, "membership_exit")
    return executor.result


def evaluate(folder=ARTIFACTS):
    data, folds, meta = load_bundle_v32(folder)
    require_universe(data, folds, meta)
    oof, training = authenticated_scores(folder, meta, "oof")
    pure, _ = authenticated_scores(folder, meta, "new_stocks_frozen")
    if not pure.new_stock.all():
        raise ValueError("Old stocks entered the frozen-cohort score file")
    cfg, stocks = stock_input()
    if tuple(stocks.symbols) != tuple(data["symbols"]):
        raise ValueError("V3.2 evaluation universe differs from its model inputs")
    market = market_with_core(stocks)
    ledger_stocks = replace(stocks, actions={key: action for key, action in market.actions.items() if key[1] != CORE})
    states, atr, above = market_inputs(cfg, stocks)
    prices = proxy_execution_bars(market)
    archive, coverage = verified_archive(market, INTRADAY, FINAL)
    sectors, sector_sources = read_sectors()
    scores = {name: daily_scores(oof, name) for name in (ENSEMBLE, RULE, *MODELS, BLEND)}
    anchor = market.calendar.index(min(scores[ENSEMBLE]))
    report = dict(status="evaluated_paper_only", end=str(FINAL), universe=len(stocks.symbols),
                  bundle_sha256=meta["bundle_sha256"], results={}, winners={}, sector_sources=sector_sources,
                  archive_coverage=coverage, model_diagnostics=training["diagnostics"],
                  training_protocol={key: value for key, value in training.items() if key != "diagnostics"},
                  random_seeds=list(RANDOM_SEEDS), pure_oos={}, readiness="NO-GO")
    for period, (start, end) in PERIODS.items():
        report["results"][period] = {}
        days = [d for d in market.calendar if start <= d <= end]
        for capital in CAPITALS:
            print(f"V3.2 evaluate {period} NT${capital:,}", flush=True)
            initial = dec(capital)

            def test(mode, name=ENSEMBLE, slip=25, *, override=None, core=True, throttle=False, official=False,
                     detail=False):
                sample = replay(cathay_config(cfg, end, capital, slip), market, archive if official else prices,
                                states, scores[name] if override is None else override, atr, above, start, end,
                                mode=mode, model=name, anchor=anchor, allow_core=core, throttle=throttle)
                stats = measure(sample.result, capital, mode)
                if detail:
                    stats["concentration"] = concentration(sample, initial, sectors)
                    stats["throttled_days"] = sample.throttled_days
                    stats["stock_buy_shares"] = {s: sum(f.shares for f in sample.result.fills
                                                        if f.symbol == s and f.side == "buy")
                                                 for s in ("2330", "2454", "2308")}
                    evidence = folder / "replay" / str(start.year) / str(capital)
                    case = f"{mode}-{name}" + ("-archive" if official else "-throttle" if throttle
                                               else "-pure" if not core else "")
                    _evidence(evidence, case, sample.result)
                return stats

            baseline = cathay_config(cfg, end, capital)
            b0 = measure(benchmark_result(stocks, start, end, initial), capital, "B0")
            etf_replay = buy_hold(baseline, market, prices, days, capital, return_executor=True)
            etf = measure(etf_replay.result, capital, ETF_BENCHMARK)
            b1 = measure(equal_weight_cathay(baseline, ledger_stocks, prices, days, anchor=anchor), capital, B1)
            theoretical, turnover, _ = equal_weight_buy_hold(stocks, days, initial)
            result = {"B0": b0, ETF_BENCHMARK: etf, B1: b1,
                      "B1_Expanded fractional reference": measure(theoretical, capital, "B1", turnover)}
            result.update({mode: test(mode, detail=True) for mode in MODES})
            key = str(capital)
            if start.year == 2019:
                report["winners"][key] = max(MODES, key=lambda mode: (result[mode]["net_total_return"],
                                                                    result[mode]["max_drawdown"]))
            winner = report["winners"][key]
            result.update({f"{winner} / {name}": test(winner, name, detail=True) for name in (RULE, *MODELS, BLEND)})
            random_runs = [test(winner, override=random_scores(scores[ENSEMBLE], seed)) for seed in RANDOM_SEEDS]
            random_net = [row["net_total_return"] for row in random_runs]
            random_p50 = median(random_net)
            random_stats = {}
            for field in ("gross_same_fills_return", "net_total_return", "cagr", "max_drawdown", "sharpe", "sortino",
                          "calmar", "mean_exposure", "annualized_turnover", "cost_fraction", "total_cost"):
                values = [row[field] for row in random_runs if row[field] is not None]
                random_stats[field] = median(values) if values else None
            random_stats["cost_breakdown"] = {k: median(r["cost_breakdown"][k] for r in random_runs)
                                               for k in ("fee", "tax", "impact")}
            random_stats["year_returns"] = {y: median(r["year_returns"][y] for r in random_runs)
                                           for y in b0["year_returns"]}
            recovered = [r["recovery"] for r in random_runs if r["recovery"]["trading_days"] is not None]
            random_stats["recovery"] = {k: median(r[k] for r in recovered) if recovered else None
                                        for k in ("trading_days", "calendar_days")}
            random_stats["recovery"]["unrecovered_runs"] = len(random_runs) - len(recovered)
            result["Random Top-K p50"] = random_stats
            for row in result.values():
                row["excess"] = {name: row["net_total_return"] - target for name, target in (
                    ("B0", b0["net_total_return"]), (ETF_BENCHMARK, etf["net_total_return"]),
                    (B1, b1["net_total_return"]), ("Random p50", random_p50))}
            sensitivity = {mode: {str(bps): test(mode, slip=bps)["net_total_return"] if bps != 25 else
                                  result[mode]["net_total_return"] for bps in SLIPPAGE} for mode in MODES}
            throttle = {m: test(m, throttle=True, detail=True) for m in MODES if m.endswith("-SlowBear")}
            for m, row in throttle.items():
                row["calmar_change"] = row["calmar"] - result[m]["calmar"] if None not in (
                    row["calmar"], result[m]["calmar"]) else None
            official = test(winner, official=True, detail=True) if start >= INTRADAY and archive else None
            report["results"][period][key] = dict(rows=result, sensitivity=sensitivity,
                                                  drawdown_guard=throttle, archive_winner=official,
                                                  regimes=dict(Counter(states[d].regime for d in days)),
                                                  random_distribution={"net_returns": random_net, "p50": random_p50,
                                                                       "p05": float(np.quantile(random_net, .05)),
                                                                       "p95": float(np.quantile(random_net, .95))})
            if start.year == 2024:
                report["pure_oos"][key] = test(winner, override=daily_scores(pure, ENSEMBLE), core=False, detail=True)
    write_json(folder / "v32_report.json", report)
    render_report(folder / "v32_report.md", report)
    return report


def render_report(path, report):
    lines = ["# V3.2b｜國泰零股與 60 日排名驗收", "", f"**真金白銀 NT$10,000 試單：{report['readiness']}**。", "",
             f"驗收母體 {report['universe']} 檔，日期截止 {report['end']}。", "", "## 試單判定", ""]
    semi = report["results"]["Semi-OOS (2024–2026-12-03)"]
    table(lines, ("本金", "Dev 選定架構", "Semi-OOS 淨報酬", "超額 B0", "超額 0050", "MDD", "年化換手", "交易成本元"),
          [(f"NT${int(capital):,}", winner, pct(row["net_total_return"]),
            pct(row["excess"]["B0"]), pct(row["excess"][ETF_BENCHMARK]), pct(row["max_drawdown"]),
            pct(row["annualized_turnover"]), num(row["total_cost"])) for capital, winner in report["winners"].items()
           for row in (semi[capital]["rows"][winner],)])
    pilot = semi["10000"]["rows"][report["winners"]["10000"]]
    b0 = semi["10000"]["rows"]["B0"]
    archive = report["archive_coverage"]
    if pilot["net_total_return"] < b0["net_total_return"]:
        pilot_recovery = pilot["recovery"]["trading_days"]
        b0_recovery = b0["recovery"]["trading_days"]
        lines.extend([f"試單組落後大盤總報酬，與同規則的隨機中位數相差 {pct(pilot['excess']['Random p50'])}。"
                      f"試單復原交易日為 {pilot_recovery if pilot_recovery is not None else '期末未復原'}，"
                      f"同期 B0 為 {b0_recovery if b0_recovery is not None else '期末未復原'}。", ""])
    if all(f"{venue}_expected" in archive for venue in ("TWSE", "TPEx")):
        lines.extend([f"盤中零股官方來源回覆覆蓋為 TWSE {archive['TWSE_replies']}／{archive['TWSE_expected']} 日，"
                      f"TPEx {archive['TPEx_replies']}／{archive['TPEx_expected']} 日。"
                      "歷史成交代理及上市零股缺口仍限制試單判定。", ""])
    lines.extend(["## 評估設定", "",
             "每個本金僅使用 Dev 淨報酬選架構，並以 MDD 作同分決勝，Semi-OOS 沿用。"
             "股票賣稅 0.3%，0050 0.1%，手續費按成交金額乘 0.1425% 再乘 0.28 向下取整，每筆至少 1 元。"
             "成交偏移每邊 25 bps，2019 至盤中零股實施前以次交易日整股收盤代理，其後用次交易日整股開盤代理。"
             "官方零股稀疏檔回放保留缺價未成交。採用成交代理、未經持續券商紙上驗收，真實滑價及成交率仍待確認。", "",
             "0050 目標為 CoreSat 牛市 50%，受一股、未交割金額與價量限制。偏離 6 個百分點觸發日常補足。"
             "同一策略的宏觀切換與災難停損均收盤決策。Recovery 從最深谷底算至嚴格超越前高。"
             "隨機控制的復原時間為已復原樣本的中位數，JSON 另記未復原樣本數。毛報酬將相同成交的成本加回期末淨值。"
             "B1 可成交版與隨機版共用一股粒度、零股費率與 60 日節奏，理論 B1 保留分股比較。", "",
             "## 預測診斷", ""])
    for sample, values in report["model_diagnostics"].items():
        lines.extend([f"### {sample}", ""])
        table(lines, ("模型", "日期", "IC", "RankIC", "ICIR", "RankICIR", "Top10–Bottom10"),
              [(name, row["days"], num(row["ic"]), num(row["rank_ic"]), num(row["icir"]),
                num(row["rank_icir"]), pct(row["spread"])) for name, row in values.items()])
    for period, capitals in report["results"].items():
        for capital, item in capitals.items():
            lines.extend([f"## {period}｜NT${int(capital):,}", "", f"Dev 選定 {report['winners'][capital]}。", ""])
            table(lines, ("項目", "毛報酬", "淨報酬", "CAGR", "MDD", "復原交易日", "復原日曆日", "Sharpe", "Sortino", "Calmar",
                          "曝險", "換手", "成本元", "成本／本金"),
                  [(name, pct(row["gross_same_fills_return"]), pct(row["net_total_return"]), pct(row["cagr"]),
                    pct(row["max_drawdown"]), row.get("recovery", {}).get("trading_days") if
                    row.get("recovery", {}).get("trading_days") is not None else "—",
                    row["recovery"]["calendar_days"] if row["recovery"]["calendar_days"] is not None else "—", num(row["sharpe"]),
                    num(row["sortino"]), num(row["calmar"]), pct(row["mean_exposure"]),
                    pct(row["annualized_turnover"]), num(row["total_cost"]), pct(row["cost_fraction"]))
                   for name, row in item["rows"].items()])
            table(lines, ("項目", "超額 B0", "超額 0050", "超額 B1", "超額 Random p50", "手續費", "交易稅", "滑價"),
                  [(name, *(pct(x) for x in row["excess"].values()),
                    *(num(row.get("cost_breakdown", {}).get(k)) for k in ("fee", "tax", "impact")))
                   for name, row in item["rows"].items()])
            table(lines, ("架構", "15 bps 淨報酬", "25 bps 淨報酬", "35 bps 淨報酬"),
                  [(mode, *(pct(row[str(bps)]) for bps in SLIPPAGE)) for mode, row in item["sensitivity"].items()])
            years = tuple(sorted(item["rows"]["B0"]["year_returns"]))
            table(lines, ("逐年淨報酬", *years), [(name, *(pct(row.get("year_returns", {}).get(y)) for y in years))
                                                       for name, row in item["rows"].items()])
            winner = item["rows"][report["winners"][capital]]
            c = winner["concentration"]
            guard = "、".join(f"{mode} {num(row['calmar_change'])}" for mode, row in item["drawdown_guard"].items())
            lines.extend([f"前十股票獲利占股票正貢獻 {pct(c['top10_positive_share'])}。"
                          f"0050 貢獻 NT${num(c['core_pnl'])}。",
                          f"Slow-Bear 帳戶回撤下調新增風險後 Calmar 差值為 {guard}。", ""])
            table(lines, ("代號", "產業", "淨損益元"), [(r["symbol"], r["sector"], num(r["pnl"])) for r in c["top10"]])
            table(lines, ("產業", "淨損益元"), [(s, num(p)) for s, p in c["sector_pnl"].items()])
            lines.extend(["## 官方零股代理對照", "", f"{item['archive_winner']['net_total_return']:.2%} 淨報酬。"
                          if item["archive_winner"] else "該區段未重播官方稀疏檔。", ""])
    lines.extend([f"## {PURE}", "", "只用 2024 年首折的原 44 股資料擬合，凍結至樣本結束。"
                  "新股自身的可見行情與基本面可產生特徵。以新股訊號重播，0050 權重留在現金。", ""])
    table(lines, ("本金", "淨報酬", "CAGR", "MDD", "Calmar", "曝險"),
          [(k, pct(r["net_total_return"]), pct(r["cagr"]), pct(r["max_drawdown"]), num(r["calmar"]),
            pct(r["mean_exposure"])) for k, r in report["pure_oos"].items()])
    lines.extend(["產業以兩所公司基本資料快照進行事後歸因。缺少歷史或下市分類時顯示未分類。"
                  "100 次隨機控制和 Dev 勝出架構共用選股槽位、停損、宏觀規則、成本和節奏。"
                  "零股回放覆蓋、完整成本、未復原天數、控制組回報、逐股歸因和輸入指紋見 JSON。", "",
                  "[國泰台股費率](https://www.cathaysec.com.tw/cathaysec/Products/TradeFee/TWS.aspx?app_action=1) · "
                  "[TWSE OpenAPI](https://openapi.twse.com.tw/) · [TPEx OpenAPI](https://www.tpex.org.tw/openapi/)"])
    write_markdown(path, lines)
