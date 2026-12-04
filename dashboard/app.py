"""Launch with scripts/run.ps1 dashboard."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import streamlit as st

from dashboard import charts
from dashboard.data import candle_input, paper, research


DB = ROOT / "data/paper_trading.db"
NUMERIC = ("淨報酬", "最大回撤", "年化周轉", "平均曝險")
DISPLAY_PLAN = dict(symbol="代號", model_score="模型分數", cross_sectional_rank="名次", planned_entry_price="參考價",
                    stop_loss_catastrophe="災難停損", target_weight="目標權重", planned_capital_ntd="計畫資金",
                    estimated_max_risk_ntd="估計風險", estimated_cost_ntd="估計成本", entry_or_exit_reason="原因",
                    model_version="模型版本", latest_status="狀態", planned_execution_date="預計成交日")


def table(rows):
    st.dataframe(rows, hide_index=True, width="stretch")


def cash(value):
    return f"NT$ {float(value):,.0f}" if value is not None else "—"


@st.cache_data(ttl=15, show_spinner=False)
def paper_data():
    return paper(DB)


@st.cache_data(ttl=15, show_spinner=False)
def research_data(track):
    return research(track, ROOT)


def run():
    st.set_page_config(page_title="台股量化研究｜交易與稽核", layout="wide")
    st.markdown("""<style>
    .stApp {background: #f8fafc; color: #172948;}
    [data-testid=stHeader] {background: #f8fafc;}
    .block-container {max-width: 87rem; padding: 2.3rem 2.4rem 3rem;}
    h1, h2, h3 {letter-spacing: -.025em;}
    h1 {color: #142a54; line-height: 1.15;}
    .stTabs [data-baseweb=tab] {min-height: 3rem; font-weight: 650;}
    .stTabs [data-baseweb=tab-highlight] {background-color: #1e40af;}
    [data-testid=stMetric] {background: #fff; border: 1px solid #d9e4f2; border-radius: .6rem; padding: .8rem 1rem;}
    @media (max-width: 48rem) {.block-container {padding: 1.5rem 1rem 2rem;}}
    </style>""", unsafe_allow_html=True)
    st.title("台股量化研究")
    account = paper_data()
    ledger = account["ledger"]
    session = ledger[-1]["session"] if ledger else "尚無日結"
    st.caption(f"TWSE 正常交易時段 · 整張 T+2 · 僅紙上交易 ｜ 帳本 {session}")
    signals, portfolio, experiments = st.tabs(("交易計畫", "紙上投組與帳本", "策略演進與樣本外驗證"))
    with signals:
        st.subheader("最近一次交易計畫")
        if account["plans"]:
            table([{label: plan.get(key) for key, label in DISPLAY_PLAN.items()} for plan in account["plans"]])
        else:
            st.info("目前沒有已入帳的交易計畫。完成盤後日結後，符合再平衡或出場條件的計畫會出現在這裡。")
        available = list(dict.fromkeys([p["symbol"] for p in account["plans"]] + account["symbols"]))
        if available:
            selected = st.selectbox("選擇標的查看日 K 與虛擬成交", available)
            bars, fills = candle_input(DB, selected)
            st.plotly_chart(charts.candle(bars, fills, selected))
    with portfolio:
        st.subheader("帳戶與交割")
        if ledger:
            latest = ledger[-1]
            for column, label, key in zip(st.columns(4), ("帳戶淨值", "已交割現金", "購買力", "持倉市值"),
                                           ("equity", "settled_cash", "buying_power", "market_value"), strict=True):
                column.metric(label, cash(latest[key]))
            st.plotly_chart(charts.equity({"紙上帳戶": dict(days=[r["session"] for r in ledger],
                values=[r["equity"] for r in ledger])}, rebased=False))
            table([dict(應付T1=cash(latest["pending_debit_t1"]), 應付T2=cash(latest["pending_debit_t2"]),
                        應收T1=cash(latest["pending_credit_t1"]), 應收T2=cash(latest["pending_credit_t2"]),
                        已實現損益=cash(latest["realized_pnl"]), 未平倉部位損益=cash(latest["unrealized_pnl"]))])
        else:
            st.info("目前沒有已入帳的日結資料。")
        if account["model"]:
            st.caption(f"凍結模型 {account['model']['version_id']} · 權重 SHA-256")
            st.code(account["model"]["weights_sha256"], language=None)
        if account["positions"]:
            st.subheader("虛擬持倉")
            table(account["positions"])
        if account["fills"]:
            st.subheader("虛擬成交紀錄")
            table(account["fills"])
    with experiments:
        st.subheader("開發期與樣本外比較")
        track_label = st.radio("整張帳戶", ("A｜300 萬", "B｜1,000 萬"), horizontal=True)
        history = research_data(track_label[0])
        if history["final_status"] != "complete":
            st.info("正式樣本外結果尚未通過資料閘門或尚未寫入。")
        if track_label[0] == "B":
            st.caption("V1、V2 只有 300 萬的歷史紀錄。此處從 Phase 2 的 1,000 萬重放開始。")
        choices = list(history["curves"])
        defaults = [name for name in ("V1 A", "V2 C2", "Phase 2 ML1", "Phase 2.5 DL2_v25",
                                     "Phase 3 DL2_v25", "Phase 3 B0") if name in choices]
        chosen = st.multiselect("比較淨值曲線", choices, default=defaults, key=f"curves-{track_label[0]}")
        if chosen:
            curves = {name: history["curves"][name] for name in chosen}
            st.plotly_chart(charts.equity(curves))
            st.plotly_chart(charts.equity(curves, drawdown=True))
        if history["comparisons"]:
            st.dataframe(history["comparisons"], hide_index=True, width="stretch",
                         column_config={k: st.column_config.NumberColumn(format="percent") for k in NUMERIC})
        period = st.radio("排名與成本區間", ("Phase 3 OOS", "Phase 2.5 開發期"),
                          index=0 if history["final_status"] == "complete" else 1, horizontal=True)
        final = period.startswith("Phase 3")
        stats = history["final" if final else "phase25"]
        rating = history["rank_oos" if final else "rank_dev"]
        if stats:
            left, right = st.columns(2)
            with left:
                st.subheader("10／20／30 bps 成本敏感度")
                st.plotly_chart(charts.costs(stats["sensitivity"], ("DL2_v25", "DL1_v25", "ENS1_v25", "Random_v25 p50")))
            with right:
                st.subheader("60 日預測排名品質")
                st.plotly_chart(charts.rank({k: v for k, v in rating.items() if k in
                    {"R2", "ML1_v25", "DL1_v25", "DL2_v25", "ENS1_v25"}}))
            lots = stats.get("lot_audit", {}).get("all", {})
            if lots:
                st.subheader("高價整張稽核")
                table([dict(Top8觀測=lots["observations"], 單張超過上限=lots["cap_block"],
                            入選且超上限=lots["selected_cap_block"], 僅受硬上限=lots["cap_only"],
                            目標不足一張=lots["target_weight_block"])])


if __name__ == "__main__":
    run()
