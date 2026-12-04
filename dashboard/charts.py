"""Reusable Plotly figures for prices, equity, drawdown and ranking."""

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots


COLORS = ("#1e40af", "#d97706", "#047857", "#9333ea", "#be123c", "#0369a1", "#475569")


def layout(fig, label, *, axis=None, height=365):
    fig.update_layout(template="plotly_white", height=height,
                      font=dict(family="Segoe UI, Microsoft JhengHei, sans-serif", color="#243956"),
                      colorway=COLORS, margin=dict(l=55, r=25, t=25, b=45), hovermode="x unified",
                      legend=dict(orientation="h", y=1.08, x=0),
                      xaxis=dict(title=label),
                      yaxis=(dict(title=axis, gridcolor="#e6edf7") if axis else dict(gridcolor="#e6edf7")))
    return fig


def candle(bars, fills, symbol):
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.07, row_heights=[.73, .27])
    if bars:
        dates = [str(r["session"]) for r in bars]
        price = {field: [float(row[field]) for row in bars] for field in ("open", "high", "low", "close")}
        fig.add_trace(go.Candlestick(x=dates, **price, name=f"{symbol} 日 K",
                                    increasing_line_color="#b84035", decreasing_line_color="#147761"), row=1, col=1)
        for key, name, color in (("sma120", "SMA120", "#334ea0"),
                                 ("catastrophe_stop", "災難停損", "#ad6109")):
            fig.add_trace(go.Scatter(x=dates, y=[r.get(key) for r in bars], name=name,
                                     line=dict(color=color, dash="dash" if key != "sma120" else "solid"),
                                     connectgaps=False), row=1, col=1)
        for entry, name, marker, color in (("buy", "虛擬買入", "triangle-up", "#1e40af"),
                                             ("sell", "虛擬賣出", "triangle-down", "#ad6109")):
            items = [f for f in fills if f["action_type"] == entry and str(f["session"]) in dates]
            if items:
                fig.add_trace(go.Scatter(x=[str(f["session"]) for f in items], y=[float(f["price"]) for f in items],
                                         mode="markers", marker=dict(size=11, symbol=marker, color=color), name=name),
                              row=1, col=1)
        flows = [r.get("institutional_net") for r in bars]
        fig.add_trace(go.Bar(x=dates, y=flows, name="外資＋投信淨買賣",
                            marker_color=["#b84035" if (v or 0) >= 0 else "#147761" for v in flows]), row=2, col=1)
    fig.update_xaxes(rangeslider_visible=False)
    fig.update_yaxes(title_text="股價（元）", row=1, col=1)
    fig.update_yaxes(title_text="法人淨買賣（股）", row=2, col=1)
    return layout(fig, "", height=530)


def equity(curves, *, drawdown=False, rebased=True):
    fig = go.Figure()
    for name, series in curves.items():
        values = np.asarray(series["values"], dtype=float)
        if len(values):
            y = values / np.maximum.accumulate(np.r_[1.0, values])[1:] - 1 if drawdown else (
                values - 1 if rebased else values)
            fig.add_trace(go.Scatter(x=series["days"], y=y, name=name, mode="lines"))
    if rebased or drawdown:
        fig.update_yaxes(tickformat=".0%")
    return layout(fig, "交易日", axis="回撤" if drawdown else "累積報酬" if rebased else "淨值（元）")


def costs(sensitivity, names):
    fig = go.Figure()
    for name in names:
        bps = sorted(int(value) for value in sensitivity if name in sensitivity[value])
        if bps:
            fig.add_trace(go.Scatter(x=bps, y=[sensitivity[str(k)][name] for k in bps], name=name,
                                     mode="lines+markers"))
    fig.update_yaxes(tickformat=".0%")
    return layout(fig, "單邊滑價（bps）", axis="淨報酬")


def rank(scores):
    fig = go.Figure()
    for field, label in (("ic", "IC"), ("rank_ic", "RankIC")):
        if scores:
            fig.add_trace(go.Bar(x=list(scores), y=[v["combined"].get(field) for v in scores.values()], name=label))
    fig.update_layout(barmode="group")
    return layout(fig, "策略", axis="60 日相關係數")
