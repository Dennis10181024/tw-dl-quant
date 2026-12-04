"""Fixed Dev selection and a frozen-input Post-Phase3 verification."""

from collections import Counter
import json
from statistics import mean

from data_collector.v3_macro_etf import CACHE, ETF, FINAL, INTRADAY, ETF_NOTICES, PC, PC_HISTORY
from portfolio.ranking_audit import _evidence, audit_metrics, equal_weight_buy_hold
from portfolio.v3_data import (
    DEV_START, DEV_END, VERIFY_START, PATH, STOCK_FRACTIONS, digest, load_inputs, proxy_execution_bars, read_scores,
    rotation_atr,
)
from portfolio.v3_odd_lot_engine import CORE, INVERSE, ENSEMBLE, MODES, MODELS, OddLotExecutor, odd_config, replay
from twquant.analytics import benchmark_result
from twquant.market import ZERO, dec
from twquant.sources import atomic, write_json


PERIODS = {"Dev": (DEV_START, DEV_END), "Post-Phase3 Verification (Semi-OOS)": (VERIFY_START, FINAL)}
CAPITALS = (10_000, 500_000)
SLIPPAGE = (15, 25, 35)
HIGH_PRICE = ("2330", "2454", "2308")


def write_markdown(path, lines):
    atomic(path, ("\n".join(lines) + "\n").encode("utf-8-sig"))


def pct(x):
    return "—" if x is None else f"{x:.4%}"


def num(x):
    return "—" if x is None else f"{x:,.2f}"


def table(lines, headers, rows):
    lines.extend(("| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)))
    lines.extend("| " + " | ".join(map(str, row)) + " |" for row in rows)
    lines.append("")


def write_quality(stocks, market, states, odd, counts, blockers):
    sources = {f: CACHE / f for f in ("macro.parquet", "etf.parquet", "odd.parquet")}
    queries = json.loads((CACHE / "odd_errors.json").read_bytes())
    macro_errors = json.loads((CACHE / "macro_errors.json").read_bytes())
    valid = [day for day in states if states[day].source == "TAIFEX"]
    first_both = next((day for day, s in states.items()
                       if s.vix == s.vix and s.pc_oi_ratio == s.pc_oi_ratio), "未取得")
    yearly_macro = {}
    continuous = None
    for day, state in states.items():
        summary = yearly_macro.setdefault(day.year, Counter())
        vix_known = state.vix == state.vix
        pc_known = state.pc_oi_ratio == state.pc_oi_ratio
        summary.update(days=1, vix=int(vix_known), pc=int(pc_known), both=int(vix_known and pc_known),
                       taifex=int(state.source == "TAIFEX"))
        continuous = (continuous or day) if vix_known and pc_known else None
    coverage = []
    for label, (start, end) in PERIODS.items():
        days = [d for d in states if start <= d <= end]
        hist = Counter(states[d].source for d in days)
        vix = sum(states[d].vix == states[d].vix for d in days)
        pc = sum(states[d].pc_oi_ratio == states[d].pc_oi_ratio for d in days)
        before = sum(d < INTRADAY and start <= d <= end for d, _ in odd)
        after = sum(d >= INTRADAY and start <= d <= end for d, _ in odd)
        missing = sum((d, s) in market.bars and (d, s) not in odd for d in days for s in market.symbols)
        coverage.append((label, len(days), vix, pc, hist["TAIFEX"], hist["TAIEX_RV20"], before, after, missing))
    lines = [
        "# V3.1｜市場資料品質與來源查核", "",
        f"股票及指數有 {len(stocks.calendar):,} 個交易日，{stocks.calendar[0]} 至 {stocks.calendar[-1]}。"
        "2015–2023 為 Dev，2024–2026 為 Post-Phase3 Verification (Semi-OOS)。",
        f"已取得資料的公司行動、價格與資料契約阻擋 **{len(blockers)}** 項。"
        f"未取得官方零股存檔 **{len(queries)}** 份。"
        "來源缺口阻擋對全期真實零股成交的驗收。官方價回放只處理已取得報價。"
        "兩組缺頁狀況見下方，替代價格回放另外標示。", "",
        "## ETF 與公司行動", "",
        "日行情取證交所股票日成交資訊。0050 配息除息日與發放日取證交所 ETF 收益分配，"
        "另與官方除權息參考價核對。00632R 的同來源清單無配息。", "",
        "00632R 於 2024-12-11 復牌，7 舊換 1 新。12-03 收盤 3.28，復牌參考價 22.96。"
        "退款按 12-04 反分割後單位淨值 22.71 四捨五入至元，12-20 入帳。"
        f" [反分割公告]({ETF_NOTICES['00632R']}) · [退款公告]({ETF_NOTICES['00632R_nav']})", "",
        "0050 於 2025-06-18 復牌，1 舊換 4 新。06-10 收盤 188.65，"
        f"復牌參考價 47.16。 [分割公告]({ETF_NOTICES['0050']})", "",
    ]
    table(lines, ("代號", "OHLCV 筆數", "配息筆數", "換發筆數", "換發停牌"),
          [(s, counts[s], counts[s+"_dividends"], counts[s+"_splits"], counts[s+"_halts"]) for s in ETF])
    lines.extend(["富邦金 2881 的兩次股票配發對個人一股以下權益以面額 10 元折現，元以下捨去。"
                  "退款個別入帳日未核定，列為未定日應收，排除於可動用現金。原始 Phase 1–4 action 保持原值。 "
                  + " · ".join(f"[{key[0]} 發行人文件]({values[1]})" for key, values in STOCK_FRACTIONS.items()), ""])
    lines.extend(["## TAIFEX 與零股涵蓋", "",
                  f"兩欄原始值首度同時可得為 {first_both}。兩欄通過因果視窗暖機後首日為 "
                  f"{valid[0] if valid else '未取得'}。VIX 採 13:45 收盤點位，"
                  "P/C 採賣權未平倉量除以買權未平倉量的官方百分比。兩者於 t 日盤後使用。",
                  f" [TAIFEX 指數專區](https://www.taifex.com.tw/indes/index.aspx) · [未平倉比 OpenAPI]({PC}) · [歷史查詢]({PC_HISTORY})", "",
                  "252 個交易日尾隨視窗、至少 200 筆有效觀測。任一欄或必要暖機缺失時改用"
                  " TAIEX 趨勢與 RV20 尾隨百分位。RV20 達 95 百分位可觸發 RED，"
                  "達 85 百分位可觸發 YELLOW。早期未取得 VIX 的日期保留缺值。",
                  f"截至末日，最近一段雙欄原始值連續涵蓋自 {continuous or '未取得'} 起。", "",
                  "2020-10-26 前採盤後零股成交價，之後採兩所公布的第一筆盤中零股成交價。"
                  "彙總行情沒有首筆成交精確時刻、首筆量、排隊順位與委託簿。交易從前日收盤後決策。 "
                  "[證交所零股歷史資料](https://wwwc.twse.com.tw/en/trading/historical/twtc7u.html) · "
                  "[櫃買中心零股交易專區](https://www.tpex.org.tw/zh-tw/mainboard/trading/rules/odd-lot.html)", ""])
    table(lines, ("區間", "交易日", "有 VIX", "有 P/C", "TAIFEX 實用日", "RV20 替補日",
                  "盤後報價", "盤中報價", "有日 K 無零股價"), coverage)
    table(lines, ("年份", "交易日", "有 VIX", "有 P/C", "雙欄皆有", "TAIFEX 實用日"),
          [(year, *[row[k] for k in ("days", "vix", "pc", "both", "taifex")])
           for year, row in yearly_macro.items()])
    lines.extend([f"TAIFEX 查詢區段缺漏 {len(macro_errors)} 個。兩所未取得的日期與 TAIFEX 缺段清單"
                  "另存於 v3_coverage.json。證交所部分公開日報回傳 307 存取限制或 HTTP 428。"
                  "缺檔和日報有檔但個股無成交都不填入官方價。",
                  "全域一致代理價的盤後時段取整股收盤，盤中取整股開盤，兩者再獨立加上零股費稅和滑價。"
                  "這類成交只能用於比較策略，不能驗收實際零股成交。", ""])
    if blockers:
        lines.extend(["## 阻擋", "", *[f"- {msg}" for msg in blockers], ""])
    lines.extend(["## 資料指紋", "", *[f"- {name} SHA-256 {digest(path)}" for name, path in sources.items()]])
    write_markdown(PATH / "v3_data_quality.md", lines)
    missing_days = {venue: sorted(key.removeprefix(f"odd-{venue}-").removesuffix(".json")
                                  for key in queries if key.startswith(f"odd-{venue}-"))
                    for venue in ("TWSE", "TPEx")}
    write_json(PATH / "v3_coverage.json", {"critical": blockers, "odd_archive_missing_days": missing_days,
                                          "macro_errors": macro_errors,
                                          "official_notices_sha256": json.loads((CACHE / "notices.json").read_bytes())})


def attribution(executor):
    sleeves = {"股票": ZERO, CORE: ZERO, INVERSE: ZERO}
    shorts, stops = [], []
    buys = {}
    for trade in executor.result.trades:
        symbol = trade.entry.symbol
        mark = trade.remaining * executor.marks[symbol]
        pnl = (sum((f.cash_change for f in trade.exits), ZERO) + trade.dividends + mark
               + trade.entry.cash_change + sum((f.cash_change for f in trade.additions), ZERO))
        sleeves[symbol if symbol in ETF else "股票"] += pnl
        if symbol == INVERSE and not trade.remaining:
            shorts.append(pnl)
            if trade.entry.trade_id in executor.inverse_stops:
                stops.append(pnl)
    for fill in executor.result.fills:
        if fill.symbol in HIGH_PRICE and fill.side == "buy":
            days = buys.setdefault(fill.symbol, {})
            days[str(fill.session)] = days.get(str(fill.session), 0) + fill.shares
    nav = executor.result.equity[-1].equity
    if abs(sum(sleeves.values(), ZERO) - (nav - dec(executor.cfg.risk.initial_cash))) > dec(".01"):
        raise ValueError("V3 sleeve PnL does not reconcile to ending NAV")
    return {"sleeves": {s: float(value) for s, value in sleeves.items()}, "red_entries": len(executor.red_entries),
            "closed_short": len(shorts), "short_win": sum(x > 0 for x in shorts) / len(shorts) if shorts else None,
            "squeeze_closed": len(stops), "worst_squeeze": float(min(stops)) if stops else None,
            "worst_short": float(min(shorts)) if shorts else None, "high_price_buys": buys}


def measure(executor, capital):
    row = audit_metrics(executor.result, dec(capital), executor.mode_name)
    green = [x[1] for x in executor.exposures if x[3] == "GREEN"]
    row.update(mean_long=mean(x[1] for x in executor.exposures),
               mean_short=mean(x[2] for x in executor.exposures),
               mean_green_long=mean(green) if green else None, attribution=attribution(executor),
               execution_fills=sum(f.side in {"buy", "sell"} for f in executor.result.fills))
    return row


def buy_hold(cfg, market, odd, days, capital, *, return_executor=False):
    executor = OddLotExecutor(cfg, market, odd, mode="0050 Buy-and-Hold")
    for i, day in enumerate(days):
        executor.step(day, [])
        executor.record_exposure(day)
        if i == 0:
            executor._target(day, CORE, dec(capital), "etf_buy_hold")
        if i >= 3:
            executor._complete_target(CORE)
    return executor if return_executor else measure(executor, capital)


def run_evaluation():
    cfg, stocks, market, states, odd, counts, blockers = load_inputs()
    write_quality(stocks, market, states, odd, counts, blockers)
    if blockers:
        raise ValueError(f"V3 quality gate found {len(blockers)} blockers; see v3_data_quality.md")
    proxy = proxy_execution_bars(market)
    scores, hashes = read_scores()
    anchor = min(scores[ENSEMBLE])
    atr = rotation_atr(cfg, stocks)
    results, winners = {}, {}
    for label, (start, end) in PERIODS.items():
        results[label] = {}
        days = [d for d in states if start <= d <= end]
        for capital in CAPITALS:
            initial = dec(capital)
            a0 = audit_metrics(benchmark_result(stocks, start, end, initial), initial, "B0")
            a1, turnover, _ = equal_weight_buy_hold(stocks, days, initial)
            b1 = audit_metrics(a1, initial, "B1", turnover)
            for ref in (a0, b1):
                ref.update(mean_long=ref["mean_exposure"], mean_short=0.)
            etf = buy_hold(odd_config(cfg, end, capital), market, proxy, days, capital)
            basket = {"B0": a0, "0050 Buy-and-Hold": etf, "B1": b1}

            def run(mode, model, slip=25, minimum=1, *, official=False):
                obj = replay(odd_config(cfg, end, capital, slip, minimum), market, odd if official else proxy, states,
                             scores[model], atr, start, end, mode=mode, model=model, anchor=anchor)
                if slip == 25 and minimum == 1:
                    folder = PATH / "replay" / ("dev" if label == "Dev" else "semi_oos") / str(capital)
                    case = ("official_" if official else "proxy_") + mode + "_" + model
                    for filename, records in (("fills", obj.result.fills), ("events", obj.result.events),
                                              ("trades", obj.result.trades)):
                        if not records:
                            (folder / case / f"{filename}.parquet").unlink(missing_ok=True)
                    _evidence(folder, case, obj.result)
                return measure(obj, capital)

            grid = {mode: {str(s): run(mode, ENSEMBLE, s) for s in SLIPPAGE} for mode in MODES}
            basket.update({mode: grid[mode]["25"] for mode in MODES})
            if label == "Dev":
                winners[capital] = max(MODES, key=lambda mode: basket[mode]["net_total_return"])
            winner = winners[capital]
            basket.update({winner + " / " + model: run(winner, model) for model in MODELS})
            commissions = {mode: run(mode, ENSEMBLE, minimum=20) for mode in MODES} if capital == 10_000 else {}
            official = {mode: run(mode, ENSEMBLE, official=True) for mode in MODES}
            official["0050 Buy-and-Hold"] = buy_hold(odd_config(cfg, end, capital), market, odd, days, capital)
            for row in basket.values():
                row["excess_b0"] = row["net_total_return"] - a0["net_total_return"]
                row["excess_0050"] = row["net_total_return"] - etf["net_total_return"]
            results[label][capital] = dict(rows=basket, sensitivity=grid, commission_20=commissions, official_prices=official,
                                           regimes=dict(Counter(states[d].regime for d in days)), sessions=len(days))
            print(f"{label}: NT${capital:,}, Dev winner {winner}", flush=True)
    report = dict(end=str(FINAL), scores_sha256=hashes, winners=winners, results=results)
    write_json(PATH / "v3_metrics.json", report)
    render_report(report)
    return report


def render_report(report):
    lines = ["# V3.1｜雙資金零股 Core–Satellite 消融", "",
             "2019–2023 為 Dev。2024–2026-12-03 為 Post-Phase3 Verification (Semi-OOS)，"
             "因 Phase 3 已檢視同一 44 檔股票的這段資料。各區間各以初始本金開帳。", "",
             "**完整期間的主表是代理價格敏感度回放。** 證交所零股存檔未能全數取得。"
             "主表統一用整股行情代理零股價格，另外用已取得的官方零股行情跑三組消融，"
             "缺報價時保留現金或延後退出。兩者的成交驗證範圍不同。", "",
             "三組共用 ENS3 等權百分位排名、EMA 0.5、40 日再平衡與 Top4／Top10 緩衝。"
             "逐資金軌依 Dev 的 25 bps 淨報酬選擇比較個別模型的模式，同一模式沿用至 Semi-OOS。"
             "長股四等份，單檔目標上限 35%。V3-B/C 的 0050 掃入門檻為 NAV 的 5%。"
             "V3-C 在 RED 目標 60% 反向 ETF，擠壓訊號觸發後同一 RED 階段不重開。", "",
             "代理價在 2020-10-26 前用整股收盤，之後用整股開盤。"
             "官方價子實驗用零股盤後成交或盤中首筆成交。"
             "手續費六折、每筆委託最低 1 元，單筆最高 999 股，拆單逐筆計費。"
             "賣出稅股票 0.3%、ETF 0.1%，雙邊各 25 bps 的滑價獨立列帳。"
             "前收股數為上限，次日價格只可因目標額度與現金限制減量。"
             "委託受 T+2 現金、價格上下限和無成交日約束。 "
             "[證券交易稅條例第 2 條](https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=G0340078)", "",
             "0050 基準支付相同零股摩擦，股息留存現金。B0 是零成本加權報酬指數，"
             "B1 是 Phase 3 的 44 檔等額零成本分數股買持。毛報酬為同成交淨損益加回交易成本。"
             "長／短曝險以收盤市值除 NAV，短曝險是 00632R 持有市值。"
             "年化周轉是雙邊成交金額除前日 NAV 後按 252 日換算。損益歸因含期末剩餘持倉估值。", ""]
    full_regimes = Counter()
    for tracks in report["results"].values():
        full_regimes.update(next(iter(tracks.values()))["regimes"])
    all_days = sum(full_regimes.values())
    lines.extend(["2019–2026 共 " + "、".join(f"{k} {v} 日 ({v/all_days:.2%})"
                  for k, v in sorted(full_regimes.items())) + "。", ""])
    lines.extend(["## 主要結果", "",
                  "各軌以 Dev 的 25 bps 最佳淨報酬模式做後續比較。下表為 Semi-OOS 代理價回放。", ""])
    verification = report["results"]["Post-Phase3 Verification (Semi-OOS)"]
    table(lines, ("初始本金", "Dev 選定", "淨報酬", "B0", "0050 買持", "B 減 A", "C 減 B"),
          [(f"NT$ {capital:,}", winner, pct(rows[winner]["net_total_return"]),
            pct(rows["B0"]["net_total_return"]), pct(rows["0050 Buy-and-Hold"]["net_total_return"]),
            f"{(rows['V3-B']['net_total_return'] - rows['V3-A']['net_total_return'])*100:+.4f} pp",
            f"{(rows['V3-C']['net_total_return'] - rows['V3-B']['net_total_return'])*100:+.4f} pp")
           for capital, view in verification.items()
           for winner, rows in [(report["winners"][capital], view["rows"])]])
    for label, tracks in report["results"].items():
        first = next(iter(tracks.values()))
        lines.extend([f"## {label}", "", "景氣日數分布 " + "、".join(
            f"{k} {v} 日 ({v/first['sessions']:.2%})" for k, v in sorted(first["regimes"].items())) + "。", ""])
        for capital, view in tracks.items():
            lines.extend([f"### NT$ {capital:,}", ""])
            candidates = view["rows"]
            table(lines, ("策略", "毛報酬", "淨報酬", "CAGR", "超額 B0", "超額 0050", "MDD",
                          "Sharpe", "Sortino", "Calmar", "長／短曝險", "GREEN 長曝險", "年化周轉"),
                  [(name, *[pct(r[k]) for k in ("gross_same_fills_return", "net_total_return", "cagr", "excess_b0",
                                                 "excess_0050", "max_drawdown")],
                    *[num(r[k]) for k in ("sharpe", "sortino", "calmar")],
                    f"{pct(r['mean_long'])}／{pct(r['mean_short'])}", pct(r.get("mean_green_long")),
                    pct(r["annualized_turnover"]))
                   for name, r in candidates.items()])
            table(lines, ("策略", "手續費 NTD (% 本金)", "稅 NTD (% 本金)", "滑價 NTD (% 本金)", "合計 NTD (% 本金)"),
                  [(name, *[f"{num(v)} ({pct(v/capital)})" for v in
                            [r["cost_breakdown"][k] for k in ("fee", "tax", "impact")] + [r["total_cost"]]])
                   for name, r in candidates.items()])
            attrs = {name: r["attribution"] for name, r in candidates.items() if "attribution" in r}
            table(lines, ("策略", "長股 PnL", "0050 PnL", "00632R PnL", "RED 進場／已閉",
                          "反向勝率", "擠壓結案數", "擠壓結案最低 PnL", "最差反向 PnL"),
                  [(name, *[num(a["sleeves"][s]) for s in ("股票", CORE, INVERSE)],
                    f"{a['red_entries']}／{a['closed_short']}", pct(a["short_win"]),
                    a["squeeze_closed"], num(a["worst_squeeze"]), num(a["worst_short"])) for name, a in attrs.items()])
            lines.extend(["擠壓欄取觸發擠壓規則且結案的最低 trade_id 淨損益。"
                          "最差反向欄涵蓋所有已結案的 00632R。", ""])
            table(lines, ("ENS3 消融", "15 bps 淨報酬", "25 bps 淨報酬", "35 bps 淨報酬"),
                  [(mode, *(pct(row[str(s)]["net_total_return"]) for s in SLIPPAGE))
                   for mode, row in view["sensitivity"].items()])
            if view["commission_20"]:
                table(lines, ("ENS3 消融", "1 元淨報酬", "20 元淨報酬", "1 元總手續費", "20 元總手續費",
                              "2330／2454／2308 買股數（1 元）", "2330／2454／2308 買股數（20 元）"),
                      [(mode, pct(candidates[mode]["net_total_return"]), pct(x["net_total_return"]),
                        num(candidates[mode]["cost_breakdown"]["fee"]), num(x["cost_breakdown"]["fee"]),
                        *["／".join(str(sum(a["high_price_buys"].get(s, {}).values())) for s in HIGH_PRICE)
                          for a in (attrs[mode], x["attribution"])])
                       for mode, x in view["commission_20"].items()])
                lines.extend(["表內是代理價回放的整數股數。逐日期成交股數存於 v3_metrics.json 的 high_price_buys。", ""])
            lines.extend(["#### 有官方零股報價才成交", "",
                          "可得日期依交易所而異。長股在缺報價時不能買進或退出，"
                          "這張表的差異也包含資料覆蓋效果。", ""])
            table(lines, ("策略", "淨報酬", "最大回撤", "成交筆數", "RED 進場", "2330／2454／2308 買股數"),
                  [(name, pct(row["net_total_return"]), pct(row["max_drawdown"]), row["execution_fills"],
                    row["attribution"]["red_entries"],
                    "／".join(str(sum(row["attribution"]["high_price_buys"].get(s, {}).values())) for s in HIGH_PRICE))
                   for name, row in view["official_prices"].items()])
            ab = candidates["V3-B"]["net_total_return"] - candidates["V3-A"]["net_total_return"]
            bc = candidates["V3-C"]["net_total_return"] - candidates["V3-B"]["net_total_return"]
            versus_b0 = candidates[report["winners"][capital]]["excess_b0"]
            lines.extend([f"0050 規則配對差（B 減 A）{ab*100:+.4f} 個百分點。"
                          f"00632R 規則配對差（C 減 B）{bc*100:+.4f} 個百分點。"
                          f"Dev 選定模式相對 B0 {versus_b0*100:+.4f} 個百分點。", ""])
    lines.extend(["## 上線界線", "",
                  "首筆成交價缺少委託到達時間、實際可得數量及同價排隊結果。"
                  "盤中停損、拆單費率和滑價須以前向虛擬成交查驗。現階段實盤判定 **No-Go**。", "",
                  "## 重現與檢查表", "",
                  "以專案的 Python 環境執行 scripts/run_v3.py 的 collect-etf、collect-macro、collect-odd、"
                  "evaluate 四個子命令。collect 命令支援 --offline 依已下載資料重新正規化。"
                  "兩段使用原 Phase 2.5／Phase 3 的 OOF Parquet，績效與原始實驗分開保存。", "",
                  "執行 .\\scripts\\run.ps1 v3-check --capital 10000 --mode V3-B 可查看最新本機快取的紙上清單。"
                  "--as-of 指定歷史收盤交易日。--account 可提供本機 JSON，"
                  "settled 是已交割現金，pending_buy 與 pending_sell 為待交割款項，"
                  "holdings 用代號對應 shares 與峰值 peak_close。00632R 可另填 inverse_peak_vix 與 same_red_squeeze_exit。"
                  "清單以可查核的本機分數和行情產生，無券商連線。"])
    write_markdown(PATH / "v3_ablation_report.md", lines)
