"""Render the final report from saved ledgers and metrics without training or replay."""

import argparse
import json
from pathlib import Path
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
from matplotlib import font_manager
from matplotlib.colors import TwoSlopeNorm
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle
from matplotlib.ticker import PercentFormatter
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "artifacts/development"
OUT = ROOT / "docs/final_report/figures"
DPI = 300
NAMES = (
    "fig1_strategy_evolution.png", "fig2_dev_equity_and_drawdown.png",
    "fig3_oos_equity_and_drawdown.png", "fig4_lot_granularity_and_ic_paradox.png",
    "fig5_cost_sensitivity_and_yearly.png", "fig6_dl_architecture_and_pipeline.png",
)
INK, MUTED, GRID = "#16263b", "#43556b", "#e0e8f1"
TEAL, AMBER, NAVY = "#067a75", "#9d540c", "#264b8b"
MODELS = ("R2", "ML1_v25", "DL1_v25", "DL2_v25", "ENS1_v25")
P50 = "Random_v25 p50"
LABELS = dict(zip(("B0", "B1", P50, *MODELS),
                  ("TAIEX B0", "Equal-weight B1", "Random p50*", "R2", "ML1 · LightGBM",
                   "DL1 · TCN", "DL2 · GRU", "ENS1"), strict=True))
STYLES = {
    "B0": ("#182840", "-", 2.1), "B1": ("#62636c", "-.", 1.35),
    P50: ("#5f6b7c", (0, (3, 2)), 1.2), "R2": ("#94733d", ":", 1.4),
    "ML1_v25": ("#b85b13", (0, (6, 2)), 1.5), "DL1_v25": ("#087e7a", "-", 1.5),
    "DL2_v25": ("#394cbb", "-", 2.15), "ENS1_v25": ("#9b4279", (0, (6, 2, 1, 2)), 1.65),
}


def read_json(path):
    return json.loads(path.read_bytes())


def set_style():
    candidates = ("Microsoft JhengHei", "Noto Sans CJK TC", "Noto Sans TC", "PingFang TC")
    installed = {font.name for font in font_manager.fontManager.ttflist}
    font = next((f for f in candidates if f in installed), None)
    plt.rcParams.update({
        "font.family": [font, "DejaVu Sans"] if font else ["DejaVu Sans"],
        "text.color": INK, "axes.labelcolor": INK, "axes.edgecolor": GRID,
        "axes.titlecolor": INK, "axes.titlesize": 13, "axes.titleweight": "bold",
        "axes.spines.top": False, "axes.spines.right": False,
        "xtick.color": MUTED, "ytick.color": MUTED, "font.size": 10.5,
        "figure.facecolor": "white", "savefig.facecolor": "white",
    })
    return font


def title(fig, main, detail):
    fig.suptitle(main, x=.063, y=.968, ha="left", fontsize=22, fontweight="bold", color=INK)
    fig.text(.064, .891, detail, fontsize=10.2, color=MUTED)


def foot(fig, note):
    fig.text(.065, .035, note, fontsize=9.2, color=MUTED)


def pct_axis(ax, axis="y", decimals=0):
    getattr(ax, f"{axis}axis").set_major_formatter(PercentFormatter(1, decimals=decimals))


def evolution(old, v2, phase2, dev, tr):
    a = dev["tracks"]["A"]["performance"]
    data = [("V1 A", old["A"]), ("V1 B", old["B"]), ("V2 C2", v2["V2 C2"]),
            ("P2 ML1", phase2["performance"]["ML1"]), ("P2.5 ML1", a["ML1_v25"]),
            ("P2.5 TCN", a["DL1_v25"]), ("P2.5 GRU", a["DL2_v25"]),
            ("Random p50*", a[P50]), ("TAIEX B0", a["B0"])]
    fig, axes = plt.subplots(1, 2, figsize=(13.8, 6.9), sharey=True)
    fig.subplots_adjust(left=.20, right=.95, bottom=.14, top=.83, wspace=.26)
    title(fig, tr("開發期策略演進", "Strategy evolution in development"),
          tr("2019–2023 · Track A · 300 萬元整張 · 同期報酬與風險",
             "2019–2023 · Track A · NT$3M whole lots · Return and risk"))
    fields = (("net_total_return", tr("累積淨報酬", "Net return")),
              ("max_drawdown", tr("最大回撤", "Maximum drawdown")))
    for ax, (field, caption) in zip(axes, fields, strict=True):
        y = np.arange(len(data))
        values = [row[field] for _, row in data]
        span = max(values + [0]) - min(values + [0])
        ax.barh(y, values, height=.57, color=[TEAL if v >= 0 else AMBER for v in values], zorder=3)
        ax.set(yticks=y, yticklabels=[name for name, _ in data], title=caption)
        ax.set_xlim(min(min(values), 0) - .25 * span, max(max(values), 0) + .25 * span)
        ax.axvline(0, color=MUTED, lw=.75)
        ax.grid(axis="x", color=GRID)
        pct_axis(ax, "x")
        for j, v in enumerate(values):
            ax.text(v + (.022 if v >= 0 else -.022) * span, j, f"{v:+.2%}",
                    ha="left" if v >= 0 else "right", va="center", fontsize=9)
    axes[0].invert_yaxis()
    foot(fig, tr("* 隨機 p50 取最接近 100 種子樣本中位數的路徑，報酬和回撤均取該路徑。",
                 "* Both p50 bars use the single simulated path nearest the 100-seed median."))
    return fig


def account_curve(path, capital, row):
    table = pq.read_table(path, columns=["session", "equity"])
    days = np.array(table["session"].to_pylist(), dtype="datetime64[D]")
    equity = np.array(table["equity"].to_pylist(), dtype=float) / capital
    if not len(days) or np.any(days[1:] <= days[:-1]) or not np.all(np.isfinite(equity)):
        raise ValueError(f"Invalid or empty equity history: {path}")
    underwater = equity / np.maximum.accumulate(np.r_[1.0, equity])[1:] - 1
    np.testing.assert_allclose([equity[-1] - 1, min(0.0, underwater.min())],
                               [row["net_total_return"], row["max_drawdown"]],
                               atol=1e-12, rtol=0, err_msg=str(path))
    return days, equity, underwater


def joint_legend(fig, names, y):
    handles = [Line2D([], [], color=STYLES[n][0], ls=STYLES[n][1], lw=STYLES[n][2],
                      label=LABELS[n]) for n in names]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(.064, y), frameon=False,
               ncol=len(names), fontsize=9.1, borderaxespad=0, handlelength=2.6, columnspacing=1.4)


def curve_panels(source, base, tr, *, oos):
    names = ("B0", "B1", P50, *MODELS) if oos else ("B0", P50, *MODELS[1:])
    fig, axes = plt.subplots(2, 2, figsize=(14.4, 8.5), sharex="col", sharey="row")
    fig.subplots_adjust(left=.085, right=.97, bottom=.12, top=.79, wspace=.13, hspace=.24)
    if oos:
        title(fig, tr("最終樣本外淨值與回撤", "One-shot OOS equity and drawdown"),
              tr(f"{source['start']} 至 {source['end']} · 預先登記主模型為 GRU",
                 f"{source['start']} to {source['end']} · GRU is the preregistered primary"))
    else:
        title(fig, tr("開發期淨值與回撤", "Development equity and drawdown"),
              tr("2019–2023 · Phase 2.5 · 兩軌使用同一排序、滑價與整張成交規則",
                 "2019–2023 · Phase 2.5 · Matched ranking, slippage and whole-lot rules"))
    joint_legend(fig, names, .85)
    for j, track in enumerate(("A", "B")):
        block = source["tracks"][track]
        for n in names:
            days, equity, underwater = account_curve(base / track / n.replace(" ", "_") / "equity.parquet",
                block["capital"], block["performance"][n])
            color, style, width = STYLES[n]
            for ax, series in zip(axes[:, j], (equity, underwater), strict=True):
                ax.plot(days, series, color=color, ls=style, lw=width)
        capital = block["capital"]
        axes[0, j].set_title(tr(f"Track {track}｜{capital//10000:,} 萬元",
                              f"Track {track} · NT$ {capital//1_000_000}M"), loc="left")
        for i, ax in enumerate(axes[:, j]):
            ax.axhline(1 if i == 0 else 0, lw=.65, color=MUTED)
            ax.grid(axis="y", color=GRID)
            ax.margins(x=.015)
        axes[1, j].xaxis.set_major_locator(mdates.YearLocator())
        axes[1, j].xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    axes[0, 0].set_ylabel(tr("淨值／起始本金", "Equity / initial capital"))
    axes[1, 0].set_ylabel(tr("距歷史高點回撤", "Drawdown from prior peak"))
    pct_axis(axes[1, 0])
    foot(fig, tr("* p50 取最接近樣本中位數的代表路徑。回撤基準納入起始本金。",
                 "* p50 uses the simulated path nearest the median. Drawdown includes initial capital in the peak."))
    return fig


def lot_diagnostic(dev, tr):
    fig, axes = plt.subplots(2, 2, figsize=(14.2, 7.8))
    fig.subplots_adjust(left=.09, right=.96, bottom=.14, top=.80, wspace=.34, hspace=.50)
    title(fig, tr("排序品質與整張投組偏離", "Ranking quality and whole-lot performance"),
          tr("2019–2023 · Phase 2.5 · 交易前排名、成交後績效及整張稽核",
             "2019–2023 · Phase 2.5 · Signal quality, execution results and lot audit"))
    x = np.arange(len(MODELS))
    rank = [dev["ranking"][n]["combined"] for n in MODELS]
    axes[0, 0].set_title(tr("A｜60 日排名品質", "A · 60-day ranking quality"), loc="left")
    for i, (key, label, color) in enumerate((("ic", "IC", TEAL), ("rank_ic", "RankIC", NAVY))):
        axes[0, 0].bar(x + (i - .5) * .33, [r[key] for r in rank], .33, label=label, color=color, zorder=3)
    axes[0, 0].legend(frameon=False, loc="upper left", ncol=2)
    axes[0, 0].margins(y=.28)
    axes[1, 0].bar(x, [r["spread"] for r in rank], .51, color=NAVY, zorder=3)
    axes[1, 0].set_title("Top 8 − Bottom 8", loc="left")
    axes[1, 0].set_ylabel(tr("60 日毛報酬差", "60-day gross spread"))
    pct_axis(axes[1, 0], decimals=1)
    a, b = (dev["tracks"][t] for t in ("A", "B"))
    axes[0, 1].set_title(tr("B｜依本金比較淨報酬", "B · Whole-lot net returns by capital"), loc="left")
    axes[1, 1].set_title(tr("單張市值超過 20% 上限", "One lot costs more than the 20% cap"), loc="left")
    a_lots, b_lots = (block["lot_audit"]["all"] for block in (a, b))
    symbols = sorted(a_lots["block_by_symbol"].keys() | b_lots["block_by_symbol"].keys())
    for i, (color, block, label) in enumerate(((TEAL, a, "Track A"), (AMBER, b, "Track B"))):
        delta = (i - .5) * .37
        axes[0, 1].bar(x + delta, [block["performance"][n]["net_total_return"] for n in MODELS],
                       .37, label=label, color=color, zorder=3)
        counts = [block["lot_audit"]["all"]["block_by_symbol"].get(s, 0) for s in symbols]
        bars = axes[1, 1].bar(np.arange(len(symbols)) + delta, counts, .37, color=color, zorder=3)
        axes[1, 1].bar_label(bars, padding=2, fontsize=8.5)
    axes[0, 1].legend(frameon=False, loc="upper left", ncol=2)
    pct_axis(axes[0, 1])
    axes[1, 1].margins(y=.18)
    axes[1, 1].set_ylabel(tr("事件次數", "Observed events"))
    for ax in axes.flat:
        ax.set_xticks(x, ("R2", "ML1", "TCN", "GRU", "ENS1"))
        ax.grid(axis="y", color=GRID, zorder=0)
        ax.axhline(0, color=MUTED, lw=.65)
    axes[1, 1].set_xticks(np.arange(len(symbols)), symbols)
    delta = {n: (b["performance"][n]["net_total_return"] - a["performance"][n]["net_total_return"]) * 100
             for n in ("ML1_v25", "ENS1_v25")}
    foot(fig, tr(f"B − A 淨報酬差：ML1 {delta['ML1_v25']:+.2f} pp、ENS1 {delta['ENS1_v25']:+.2f} pp。"
                 f"超上限 {a_lots['cap_block']} → {b_lots['cap_block']} 次，僅由硬上限阻擋 {a_lots['cap_only']}／{b_lots['cap_only']} 次。",
                 f"B minus A: ML1 {delta['ML1_v25']:+.2f} pp, ENS1 {delta['ENS1_v25']:+.2f} pp. "
                 f"Cap breaches: {a_lots['cap_block']} to {b_lots['cap_block']}. Sole-cause blocks: {a_lots['cap_only']}/{b_lots['cap_only']}."))
    return fig


def cost_years(dev, oos, tr):
    names = ("B0", "B1", P50, *MODELS[1:])
    fig = plt.figure(figsize=(14.4, 9))
    gs = fig.add_gridspec(2, 2, left=.115, right=.92, bottom=.13, top=.80, wspace=.30, hspace=.43,
                          height_ratios=(.9, 1.1))
    title(fig, tr("成本敏感度與逐年走勢", "Cost sensitivity and calendar-year performance"),
          tr("上：10／20／30 bps 重跑｜下：10 bps 年度淨報酬｜每欄一種本金",
             "Top: 10 / 20 / 30 bps replays. Bottom: annual net return at 10 bps. One column per capital."))
    joint_legend(fig, (P50, *MODELS[1:]), .855)
    years = tuple(map(str, range(2019, 2027)))
    matrix = [np.array([[(dev if int(year) < 2024 else oos)["tracks"][track]["performance"][n]
                         ["year_returns"][year] for year in years] for n in names]) for track in ("A", "B")]
    norm = TwoSlopeNorm(vmin=min(v.min() for v in matrix), vcenter=0, vmax=max(v.max() for v in matrix))
    for j, track in enumerate(("A", "B")):
        ax = fig.add_subplot(gs[0, j])
        ax.set_title(tr(f"Track {track}｜滑價重跑", f"Track {track} · Slippage replays"), loc="left")
        for n in (P50, *MODELS[1:]):
            color, _, width = STYLES[n]
            for result, ls, marker in ((dev, "-", "o"), (oos, "--", "s")):
                bps = (10, 20, 30)
                values = [result["tracks"][track]["sensitivity"][str(b)][n] for b in bps]
                ax.plot(bps, values, color=color, lw=width, ls=ls, marker=marker, ms=4)
        ax.set_xticks((10, 20, 30))
        ax.set(ylim=(0, 1), xlabel=tr("單邊滑價（bps）", "One-way slippage (bps)"))
        if j == 0:
            ax.set_ylabel(tr("累積淨報酬", "Cumulative net return"))
        pct_axis(ax)
        ax.grid(axis="y", color=GRID)
        heat = fig.add_subplot(gs[1, j])
        heat.set_title(tr(f"Track {track}｜年度淨報酬", f"Track {track} · Annual net returns"), loc="left")
        image = heat.imshow(matrix[j], cmap="BrBG", norm=norm, aspect="auto")
        heat.set_xticks(np.arange(len(years)), [*years[:-1], "2026\nYTD"])
        heat.set_yticks(np.arange(len(names)), [LABELS[n].split(" · ")[0] for n in names])
        heat.tick_params(length=0)
        heat.axvline(4.5, color=INK, lw=1.5)
        heat.add_patch(Rectangle((2.51, -.48), .98, len(names) - .04, fill=False, lw=1.8, ec="#8e480c"))
        for row, col in np.ndindex(matrix[j].shape):
            value = matrix[j][row, col]
            r, g, b, _ = image.cmap(image.norm(value))
            color = "white" if .2126 * r + .7152 * g + .0722 * b < .48 else INK
            heat.text(col, row, f"{value:.1%}", ha="center", va="center", fontsize=8.7, color=color)
    cax = fig.add_axes([.939, .13, .012, .30])
    fig.colorbar(image, cax=cax, format=PercentFormatter(1, decimals=0))
    foot(fig, tr("實線／圓點：開發期。虛線／方點：OOS。框線為 2022 年。* 年度隨機值取代表路徑，成本取精確樣本分位。",
                 "Solid/circle: development. Dashed/square: OOS. Box: 2022. * Annual random values use a representative path; costs use exact quantiles."))
    return fig


def pipeline(dev, tr):
    p = dev["protocol"]["parameters"]
    fig = plt.figure(figsize=(14.4, 7.7))
    title(fig, tr("雙分支排名模型與執行流程", "Dual-branch ranker and execution pipeline"),
          tr("Phase 2.5 凍結版 · 排名損失用於訓練 · 標的選擇與交易使用凍結模型分數",
             "Frozen Phase 2.5 · Loss trains the ranker; frozen scores drive portfolio decisions"))
    ax = fig.add_axes([.055, .11, .90, .74])
    ax.axis("off")

    def box(x, y, w, h, heading, body, color=NAVY):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.010,rounding_size=.013",
                                   transform=ax.transAxes, fc="#f5f8fc", ec=color, lw=1.15))
        ax.text(x+.016, y+h-.045, heading, transform=ax.transAxes, fontsize=11, weight="bold", color=color, va="top")
        ax.text(x+.016, y+h-.106, body, transform=ax.transAxes, fontsize=9.2, linespacing=1.5, va="top")

    def arrow(p1, p2, color=MUTED):
        ax.add_patch(FancyArrowPatch(p1, p2, transform=ax.transAxes, arrowstyle="-|>", mutation_scale=12,
                                    color=color, lw=1.12, shrinkA=0, shrinkB=0))

    box(.01, .59, .18, .24, "X_seq · 20 × 12",
        tr("報酬、K 棒、量價與法人\n各折訓練尺度", "Returns, bars, volume, flows\nTraining-only scalers"))
    box(.01, .17, .18, .24, "X_tab · 28",
        tr("截面、總經與營收\n含 5 個營收觀測遮罩", "Cross-section, macro, revenue\nIncludes 5 observation masks"))
    box(.23, .69, .26, .24, tr("因果擴張 1D-TCN", "Causal dilated 1D-TCN"),
        f"k=3 · d=1/2/4 · 32 ch\n{tr('時序向量', 'Temporal vector')} 64 · {p['DL1_v25']:,} {tr('參數', 'parameters')}")
    box(.23, .41, .26, .21, "GRU + Attention", f"GRU(12 → 32) · 20 steps\n{p['DL2_v25']:,} {tr('參數', 'parameters')}")
    box(.23, .11, .26, .23, tr("表格分支", "Tabular branch"), "LayerNorm → Linear(28, 32)\nGELU → Dropout")
    box(.55, .42, .19, .27, tr("特徵融合與分數", "Fusion and score"),
        tr("串接時序與表格向量\nMLP → 每股一個分數", "Concatenate branches\nMLP → one stock score"))
    box(.79, .65, .20, .27, tr("訓練｜依日期分組", "Train · date grouped"),
        "ListNet · IC · Huber\nPurged Walk-Forward", TEAL)
    box(.79, .14, .20, .33, tr("執行｜TopK 緩衝", "Replay · TopK buffer"),
        tr("SMA200 與波動曝險\n整張、上限與 T+2\nt+1 開盤起執行",
           "SMA200 and vol exposure\nWhole lots, caps, T+2\nExecution from t+1 open"), AMBER)
    for p1, p2 in (((.201, .72), (.219, .81)), ((.201, .69), (.219, .52)), ((.201, .28), (.219, .225)),
                   ((.501, .80), (.539, .63)), ((.501, .51), (.539, .55)), ((.501, .225), (.539, .46))):
        arrow(p1, p2)
    arrow((.75, .62), (.779, .77), TEAL)
    arrow((.75, .48), (.779, .33), AMBER)
    foot(fig, tr("TCN 與 GRU 為獨立模型，各自融合自己的時序向量與表格向量。",
                 "TCN and GRU are separate models. Each independently fuses its temporal and tabular representations."))
    return fig


def verify(output):
    for name in NAMES:
        path = output / name
        with Image.open(path) as fig:
            dpi = fig.info.get("dpi", (0, 0))
            if fig.format != "PNG" or min(fig.size) < 1600 or min(dpi) < 299 or max(dpi) > 301:
                raise ValueError(f"Invalid 300 DPI figure: {path}")
            fig.verify()
        with Image.open(path) as fig:
            if not any(lo != hi for lo, hi in fig.convert("RGB").getextrema()):
                raise ValueError(f"Blank figure: {path}")
        print(f"Verified {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if args.verify_only:
        verify(args.out)
        return
    args.out.mkdir(parents=True, exist_ok=True)
    old, v2, p2, dev = (read_json(DEV / name) for name in
        ("metrics.json", "v2/metrics.json", "v2_ranking_metrics.json", "v25_ranking_metrics.json"))
    final = read_json(ROOT / "artifacts/oos/final_oos_metrics.json")
    if final.get("status") != "complete":
        raise ValueError("A completed, registered OOS result is required")
    font = set_style()
    print(f"Figure text: {font or 'English fallback'}")
    tr = lambda zh, en: zh if font else en
    builders = (
        lambda: evolution(old, v2, p2, dev, tr),
        lambda: curve_panels(dev, ROOT / "artifacts/ml_dataset/replay_v25", tr, oos=False),
        lambda: curve_panels(final, ROOT / "data/oos/replay", tr, oos=True),
        lambda: lot_diagnostic(dev, tr),
        lambda: cost_years(dev, final, tr),
        lambda: pipeline(dev, tr),
    )
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=r"Glyph .* missing from font.*", category=UserWarning)
        for name, build in zip(NAMES, builders, strict=True):
            fig = build()
            fig.savefig(args.out / name, dpi=DPI)
            plt.close(fig)
    verify(args.out)


if __name__ == "__main__":
    main()
