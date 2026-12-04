# 第一階段工作包與驗收

| 工作包 | 狀態 | 結果與待處理項目 |
|---|---|---|
| WP00 研究審查 | PARTIAL | 已查核任務列出的文獻、官方交易制度及開源原始碼。缺 Gemini 原始報告，逐條對讀尚待完成。 |
| WP01 專案環境 | PASS | Windows CPython 3.12、固定套件、PowerShell 安裝與執行。RTX 5070 實際通過 PyTorch CUDA 矩陣乘法及反向傳播。 |
| WP02 歷史資料 | PASS | 原五檔 24 項阻擋已歸零。78 檔歷史候選中有 44 檔通過。匯入兩個交易所的歷史終止及轉板資料，34 檔排除原因可查。 |
| WP03 策略訊號 | PASS | V1 回檔與 V2 Momentum–VCP 皆採點時資料、隔日開盤進場。V2 增加市場閘門、相對強度、波動收縮及放量突破。 |
| WP04 出場風控 | PASS | V2 回測包含固定 3R 的 A2、2R／3R 分批與剩餘部位的 B2、整筆移動停損的 C2。B2 實際成交 14 筆 TP1、9 筆 TP2。 |
| WP05 回測引擎 | PASS | V1 與 V2 共用日 K 執行與 T+2 帳本。V1 重放對帳涵蓋成交、交易與指標。整張與零股使用各自市場資料，真實零股回放仍待資料。 |
| WP06 開發回測 | PASS | 44 檔的 2019–2023 回測中，V1 A／B／C 淨報酬 −26.27%／−31.20%／−26.96%，V2 A2／B2／C2 為 −0.77%／+5.80%／+12.94%。 [V1 診斷](artifacts/development/v1_diagnosis.md) · [V2 報告](artifacts/development/v2_backtest_report.md) |
| WP07 標籤管線 | PASS | V1 有 2,117 筆具備完整 20 日特徵的標籤。V2 的 211 筆訊號中有 190 筆可用標籤，2019–2023 驗證折分別為 30／34／24／1／26 筆。 |
| WP08 模型 | PARTIAL | CUDA 與三種裝置選擇已驗證。V2 樣本低於訓練門檻，本輪未訓練或校準。2024 年起仍封存。 |
| WP09 測試 | PASS | 原有 54 項及 V2 新增 16 項測試全數通過，涵蓋未來資料擾動、分批停利、移動停損、滯漲出場及整筆交易淨勝率。 [測試紀錄](artifacts/verification/pytest.txt) |
| WP10 共用架構 | PASS | 本輪交付交易核心的逐日介面。SQLite、前向虛擬交易、排程及 Dashboard 歸下一階段。 |

## 優先待辦

- 補齊 34 檔被排除的公司行動及停復牌證據，並加入歷史新掛牌名冊。驗證 2833 類跨代號換股與實際零股撮合資料。
- 以點時名冊把通過品質驗收的股票池擴至約 120–150 檔，重算 V2 標籤與各折樣本數。通過訓練門檻後，先跑共用折的 Logistic Regression 和 LightGBM，再測 TCN 的增量效果。
- 取得 Gemini 原始研究報告，逐項核對本輪研究審查已定位的公式、引用與交易制度。
- 比較過程固定最終樣本外範圍，確認同交易數對照與成本敏感度。

## Phase 2 橫斷面排名

| 工作包 | 狀態 | 結果與待處理項目 |
|---|---|---|
| 點時特徵、標籤和切分 | PASS | 指定快照產出 17,236 筆特徵、17,001 筆有效標籤，使用 2019–2023 五個 expanding folds，按標籤結束日 purge 並留 20 個交易日間隔。 |
| Top-K、波動管理與交易帳本 | PASS | R1、三個模型和 100 個隨機種子共用開盤委託與 T+2。逐筆紀錄保留未成交、整張殘餘及期末持倉。 |
| 三種模型的開發期訓練 | PASS | LightGBM 用 CPU，TCN／GRU 用 RTX 5070 CUDA。三種模型均跑完五折、三個種子。 |
| 比較與穩健性 | PASS | 四個排名策略均未超越 B0 或 B1。已完成 10／20／30 bps、區塊重抽樣及 DSR。 [Phase 2 報告](artifacts/development/v2_ranking_report.md) |
| Colab 可攜流程 | LOCAL PASS | 本機用相同共享程式訓練及回放，已檢查封裝與診斷圖。雲端執行尚未驗證。 |
| 正式樣本外回放 | SEALED | 2024-01-01 起維持封存。 |

## Phase 2.5｜60 日排名與整張雙軌回測

| 工作包 | 狀態 | 結果與待處理項目 |
|---|---|---|
| 月營收點時資料 | PASS | 44 檔、4,998 筆，次月 10 日之後第一個交易日才可用。2330 兩個月的金額與 MOPS 一致。2023-12 的來源索引在 2024 年，整月留在封存區段。 [資料驗收](artifacts/verification/revenue_data_quality.md) |
| 60 日目標與宏觀特徵 | PASS | 16,189 列、15,611 筆有效標籤。五折按標籤結束日 purge 並隔 60 個交易日。市場特徵尺度只以訓練日擬合。 |
| 模型與集成 | PASS | LightGBM、TCN、GRU 完成五折三種子，並比較 R2、50/50 排名集成。TCN 和 GRU 使用本機 RTX 5070。 |
| 3M／10M 整張回放 | PASS | DL2_v25 在 300 萬組淨報酬最高（+87.9414%），ENS1_v25 在 1,000 萬組最高（+92.4767%）。兩組最高都低於 B0、B1。各軌完成 100 種子與三檔成本敏感度。 [回測](artifacts/development/v25_ranking_report.md) · [整張稽核](artifacts/development/v25_lot_audit.md) |
| 回歸與反洩漏 | PASS | 89 項測試全數通過。 [測試紀錄](artifacts/verification/pytest.txt) |
| Colab 輸入與 notebook | LOCAL PASS | 從 Phase 2.5 輸入 ZIP 解壓、在本機 CUDA 執行 notebook 各程式碼單元，OOF 與訓練紀錄雜湊均一致。雲端執行尚未驗證。 |
| Gemini 審查 | READY | 使用 `scripts/package_phase25_review.py` 從本機提交封裝報告、驗收紀錄與原始碼。 |
| 樣本外與外推 | SEALED | 2024-01-01 起維持封存。月營收原始申報版本與較晚更正未逐筆查證。 |

## Phase 3｜一次性樣本外與紙上交易

| 工作包 | 狀態 | 查核結果 |
|---|---|---|
| 樣本外資料 | PASS | 固定 44 檔，2024-01-02 至 2026-12-03 共 707 個交易日。以交易所及 MOPS 核對 11 項阻擋後歸零。先前已停止交易的 2833、3474 保留在母體。 [資料驗收](artifacts/oos/oos_data_quality.md) |
| 凍結協定與雙軌 | COMPLETE | 依 `f43dae1` 完成三折與每軌三種滑價、各 100 個控制種子。預先登記主模型 GRU 的淨報酬為 +42.6294%／+51.7741%，兩軌研究門檻均未通過，實盤 No-Go。 [樣本外結果](artifacts/oos/final_oos_report.md) |
| 生產權重 | VERIFIED | 模型 `DL2_v25-2026-3b3438fafafd`，最後訓練標籤終點 2025-09-25。三種子權重、尺度和凍結版本皆有指紋。 |
| 紙上交易 | PASS | SQLite 追加式帳本，虛擬開盤成交與 T+2。乾跑撤銷寫入，盤後重跑保留既有紀錄。排程只預覽。 [紙上交易驗收](artifacts/verification/paper_trading_smoke.md) |
| 儀表板與回歸 | PASS | 本機 Streamlit 啟動，Plotly 圖表、表格與 SQLite 讀取通過測試。原有 89 項與新增 6 項測試共 95 項全數通過。 [測試紀錄](artifacts/verification/pytest.txt) |
