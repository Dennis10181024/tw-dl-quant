# 台股深度學習量化交易系統

本專題用相同的訊號、交易成本及資金限制，比較台股波段交易的出場規則。第一階段提供 FinMind 資料管線、事件驅動回測、整筆淨損益標籤及時間切割。模型訓練等公司行動及樣本量驗收後開始。

## Phase 1.8

用通過品質檢查的 44 檔快照重放 V1 並比較 Momentum–VCP 的 A2／B2／C2 出場。績效區間為 2019–2023 年，標籤區間為 2015–2023 年。重現時需先備妥本機快照 `740590ab7ad54886d15c` 及 Phase 1.5 標籤 Parquet。 [V1 成本診斷](artifacts/development/v1_diagnosis.md) · [V2 回測報告](artifacts/development/v2_backtest_report.md)

```powershell
.\scripts\run.ps1 phase18
```

## Phase 3

一次性樣本外研究沿用 `f43dae1`，主模型固定為 GRU（DL2_v25）。先核對資料，再由固定程式跑 2024、2025、2026 三折，保留兩種整張本金、成本與隨機對照。 [預先登記](artifacts/oos/preregistered_protocol.md) · [資料查核](artifacts/oos/oos_data_quality.md) · [最終樣本外報告](artifacts/oos/final_oos_report.md)

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pip install -r requirements-phase3.txt
.\.venv\Scripts\python.exe -X utf8 scripts/run_phase3.py collect
.\.venv\Scripts\python.exe -X utf8 scripts/collect_phase3_exchange.py --details
.\.venv\Scripts\python.exe -X utf8 scripts/run_phase3.py verify
.\.venv\Scripts\python.exe -X utf8 scripts/run_phase3.py evaluate
.\scripts\run.ps1 paper-init --capital 3000000 --model DL2_v25
.\scripts\run.ps1 paper-daily --dry-run
.\scripts\run.ps1 paper-daily
.\scripts\run.ps1 dashboard
```

先安裝本機 CUDA 版 PyTorch 與 RTX 5070 支援輪檔。正式 OOS 已完整寫出時，`evaluate` 僅讀取同一份成果。資料品質不符會留下逐項紀錄，不產生正式績效。行情、權重與 SQLite 帳戶僅存本機。紙上盤後命令在台北時間 21:30 以後才採用當日行情，並核對來源日期與既有帳本。乾跑撤銷 SQLite 交易。若漏掉一個實際交易日或輸入修訂先前行情，流程會停下來等待對帳。下一交易日尚未公告時，計畫保留未定日期，下一筆實際交易日才依委託規則處理。

下方第一行只預覽排程。確認 Windows 時區為台北、資料與模型就緒後，可自行執行第二行，週一至週五 21:45 盤後更新。盤後流程只有虛擬成交。 [紙上交易驗收](artifacts/verification/paper_trading_smoke.md)

```powershell
.\scripts\register_paper_task.ps1
.\scripts\register_paper_task.ps1 -Register
```

## Phase 2.5

排名樣本使用 60 日可交易目標、點時月營收及五個 walk-forward 驗證折。固定使用已驗證的 44 檔歷史快照。回放需有 Phase 2 的原始排名資料包及其 OOF 預測，供同本金基準核對。 [Phase 2.5 回測](artifacts/development/v25_ranking_report.md) · [月營收驗收](artifacts/verification/revenue_data_quality.md)

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/run_phase25.py collect
.\.venv\Scripts\python.exe -X utf8 scripts/run_phase25.py all --offline --device cuda
.\.venv\Scripts\python.exe -X utf8 scripts/package_phase25_review.py
```

本機輸出 `artifacts/ml_dataset/ranking_v25_colab_inputs.zip` 供 notebook 訓練，`artifacts/review/phase25_gemini_handoff.zip` 從已提交的報告及原始碼封裝。

## Phase 1.5

五檔受阻案件已用 TWSE 比對與 MOPS 公告逐筆核對。清理五檔與建立歷史擴充池使用同一驗收閘門。2024 年起的行情仍封存。 [資料驗收](artifacts/verification/data_quality.md) · [公司行動證據](docs/phase15_source_review.md)

```powershell
# 原五檔，這台電腦保留了下載的原始回應
.\scripts\run.ps1 download --offline --reviewed configs/phase15_five_reviewed.json

# 從 2015 年的 TWSE/TPEx 歷史橫截面形成股票池，再套用當日可知的 20 日流動性
.\scripts\run.ps1 lifecycle --out data/phase15/lifecycle.csv
.\scripts\run.ps1 download --pool dev_pool_50 --lifecycle data/phase15/lifecycle.csv --reviewed configs/phase15_five_reviewed.json
.\.venv\Scripts\python.exe scripts/collect_public_notices.py --out data/phase15/public_notices.json
.\.venv\Scripts\python.exe scripts/collect_exchange_references.py --out data/phase15/auction_references.json
.\scripts\run.ps1 download --offline --pool dev_pool_50 --lifecycle data/phase15/lifecycle.csv --reviewed configs/phase15_five_reviewed.json --issuer-notices data/phase15/public_notices.json --opening-references data/phase15/auction_references.json
# 把上一行輸出的待覆核快照目錄代入下行。品質未通過時 download 回傳 2。
.\.venv\Scripts\python.exe scripts/collect_exchange_references.py --out data/phase15/auction_references_v2.json --details-from data/processed/YOUR_SNAPSHOT/manifest.json
.\scripts\run.ps1 download --offline --pool dev_pool_50 --lifecycle data/phase15/lifecycle.csv --reviewed configs/phase15_five_reviewed.json --reviewed configs/phase15_expanded_reviewed.json --reviewed configs/phase15_issuance_reviewed.json --issuer-notices data/phase15/public_notices.json --opening-references data/phase15/auction_references_v2.json --admit-reviewed
```

兩個股票池都由 `configs/universe.yaml` 設定。 `dev_pool_50` 的 2015 年名冊列 58 檔上市、20 檔上櫃，每天最多納入 60 檔。 `full_liquid_pool` 可用 220 檔歷史候選，每天最多選 200 檔。實際進入候選需要當時股價至少 15 元、20 個交易日平均成交金額至少 1 億元，並通過各標的品質查驗。 `--admit-reviewed` 將被排除的代號和原因放進快照，這類資料品質篩選本身可能帶來選擇偏差。規模擴大時先下載 `--pool full_liquid_pool`，股利公告腳本也加同名 `--pool`。匿名或帶 Token 的每小時上限由供應商與本機共同限制。HTTP 402 時等待額度回復後，重跑同一指令可沿用已保存的快取。

歷史生命週期使用兩個交易所逐年限定的終止清單。若另有掛牌、合併、轉板公告，`--lifecycle` 接受 `market,symbol,event,effective,announced_at,source,continuity` 欄位。已確認同一證券轉板可註記 `same_security`。覆蓋範圍依匯入檔與當時名冊為準。

回測的整張模式預設最低費 20 元、滑價 10 bps。零股模式最低費 1 元、滑價 30 bps，限制每委託 1–999 股，且須指定 `--lot-mode odd_lot --odd-bars <csv>`。該 CSV 欄位為 `session,symbol,open,high,low,close,volume,turnover,first_match,source`，第一筆撮合時間以盤中零股來源紀錄為準。盤後以 T+2 分別記錄已交割現金與兩個交易日內的應收、應付，買進前保留未交割應付，仍未到帳的賣出款不計入購買額度。出價到漲、跌停時採開盤就保守拒買或延後賣，當日高低價只在後續盤中或收盤階段使用。 [TWSE 交易制度](https://www.twse.com.tw/en/products/system/trading.html) · [TWSE 交割](https://www.twse.com.tw/en/about/company/service.html)

`check_environment.ps1 -Device cuda` 會實際執行 CUDA 矩陣乘法並檢查雙輸入梯度。若要重建本機 GPU 測試環境，可在已安裝 Windows x64 CPython 3.12 的 `.venv` 執行 `python -m pip install "torch==2.11.0+cu130" --index-url https://download.pytorch.org/whl/cu130`。模型入口 `prepare-training --dataset <dataset-dir> --device auto|cuda|cpu` 會核對前樣本外區間、資料指紋與各折樣本門檻，成功才交付運算裝置設定。 [PyTorch Windows wheel](https://pytorch.org/get-started/previous-versions/)

## Windows 快速開始

在專案根目錄執行。環境需 Windows x64 CPython 3.12 與 Git。預設安裝 PyArrow、pytest 及固定版本的依賴。若 `python` 指向 MSYS，而 Windows 的 `py` 未找到 3.12，使用 `-PythonExe` 傳入 Windows 版 `python.exe` 的完整路徑。本機已建立並測試 `.venv`。

```powershell
.\scripts\setup.ps1
.\scripts\check_environment.ps1
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
.\scripts\run.ps1 demo --out data/demo
```

`check_environment.ps1` 列出 GPU、驅動、CUDA 運算能力與 PyTorch 狀態。若目標環境已有 PyTorch，會嘗試在 GPU 建立小張量。此階段的套件鎖定檔只安裝資料管線與測試使用的套件。Blackwell 可用的 PyTorch Windows wheel 請以官方安裝矩陣為準。 [PyTorch 安裝指引](https://pytorch.org/get-started/locally/) · [CUDA 12.8 與 Blackwell 支援說明](https://pytorch.org/blog/pytorch-2-7/)

## 下載、查核及執行

```powershell
# 免 Token 即可下載已驗證的 2330 開發區間
.\scripts\run.ps1 download --symbols 2330
# 本機已有原始回應時可離線重建同一快照
.\scripts\run.ps1 download --offline --symbols 2330
.\scripts\run.ps1 backtest --start 2019-01-01 --end 2023-12-31 --out artifacts/development

# 五檔資料的驗證屬獨立工作，存在資料品質問題時會留下快照及明細
.\scripts\run.ps1 download --offline --symbols 2330 2317 2454 2308 2881
```

下載顯示快照目錄。後續指令可加 `--snapshot data/processed/<id>` 鎖定它，因為預設快照會隨最後一次下載更新。遇到 `quality.critical` 時回測會拒絕啟動。跨時間的固定樣本只用於除錯與開發期實驗。下載原始 JSON 以請求索引指向 SHA-256 檔案，已完成的年度請求會在重跑時略過；`--refresh` 更新索引，保留原有內容雜湊檔。可在 PowerShell 環境變數或從 `.env.example` 複製的 `.env` 設定 `FINMIND_TOKEN`，以適用的 API 權限取得資料。 `--official-limits` 可嘗試單股限價表。

回測以 2015–2018 年建立初始特徵與 MAE/MFE 分布，績效表衡量 2019–2023 年。Phase 1 的初始比較使用 2330，Phase 1.5 的報告記錄通過擴充審核的股票池。2024 年起的行情、特徵及標籤由程式硬性封存。 [開發期回測](artifacts/development/backtest_report.md) · [工作包與驗收](TODO.md)

公開儲存庫保留程式、回測摘要、模擬交易及驗收紀錄。完整的逐日淨值曲線、特徵和標籤 Parquet 由上述指令在本機重建。行情來源為 FinMind，並以 TWSE 公開檔案抽查。 [FinMind 資料授權說明](https://finmind.github.io/Disclaimer/)

## 資料與執行契約

- 時間按台北時間保存。t 日 21:30 盤後確認，最早 t+1 交易日所選市場的首筆撮合進場。訊號需要 EMA20 > EMA60、收盤站上 EMA20、低點落在 EMA20 的 0.75 ATR 內、收盤高於當日開盤及前收、五日外資和投信淨買超，以及二十日平均成交金額門檻。
- `bars_raw` 提供成交、漲跌幅與升降單位。 `bars_causal` 自適用公司行動當日起向前鏈接尺度，EMA 與 ATR 輸入使用這個一致的尺度，交易訊號轉回原價單位。法人一個類別缺值時拒絕發出需要該資料的訊號。
- 模擬普通股整張交易。如果只有一張，B 使用單一 TP2；分批停利移動的新保護價隔日生效。同步訊號依代號排序，以開盤前已知成交金額限制委託。日 K 同時觸及停損停利時優先停損。跳空用開盤成交價，限價側不可成交時延至下一個可執行時點。滑價以獨立成本扣除；盤中回測按合法觸及價計算，不以滑價構造超出日 K 的成交價。
- 公司行動按生效日處理。現金股利先記應收，發放日併回現金。換股比例與新股交付日期須可追溯；庫存有可交付數量限制。零股餘額保留，畸零股、併購、特殊退款與交割事件須另行對帳。價格無法驗證、全天停牌或資料缺漏時維持不可成交狀態。
- `download --reviewed <json>` 可匯入審查過的 `actions`、`memberships`、`status`，每列需要 `source`。公司行動欄位見 `market.Action`，停復牌欄位為 `date, stock_id, status, source`，僅支持覆蓋全天狀態。股票池欄位為 `symbol, first_session, last_session, known_at, exit_announced_at, source`，結束日期和公告時間須成對。第一次規模化回測前，仍需補齊逐年掛牌、下市櫃及處置狀態。
- `A/B/C/trades.csv` 每筆對應完整交易。 `fills.csv` 保留每次成交及費用，`events.csv` 留下拒絕及延後原因，`equity_curve.csv` 保留每日淨值。0 為不含個別委託成本的加權報酬指數。 `paired_exit_outcomes.csv` 為固定兩張的逐候選比較。範例與正式結果均附設定、資料版本及來源摘要。
- 候選買入與出場使用同一引擎。獨立候選標籤採固定一張及 Exit A，以完整部位含成本的淨損益給 0/1；實際投組交易另存對照欄位。Triple-Barrier 比較標籤以同一 A 的上障礙、下障礙與到期分別編為 +1、-1、0。到期正淨報酬可以同時具備正 Meta 標籤與 0 障礙標籤。沒有成交或期末未結束使用空標籤。各折依實際結束時間 purge，邊界保留設定的交易日間隔，最後一年仍服從資料截點。
- 訓練輸入只有 `dataset/sequences.parquet` 的白名單 20 日序列。 `candidates.parquet` 記錄訊號時間與輸入可用性。 `outcomes.parquet` 包含成交跟未來結果，用於標籤研究與驗證。 `initial_excursions.json` 只看初始期所有完整參考交易，按 Exit A 截尾後的價格極端值計算，輸出描述統計供之後校準。分批後的 MAE/MFE 描述價格路徑，未按剩餘股數加權。

## 日 K 與研究邊界

回放只知道日 K 價格區間，無法重建盤中訂單簿、到價順序或可成交量。初版依整張、市場可用現金和保守排隊假設模擬，未重建券商交割與股利個別稅負。漲跌停或跳空可能造成虧損超過單筆預算。成交、資金與回撤是研究模擬值；缺少歷史母體和可信發布快照會影響外推。

未建立即時訊號排程或圖形介面。 `Executor.step(day, signals)` 可供後續虛擬交易依交易時點反覆使用，當前輸入是完整歷史日 K。 [下一階段](ROADMAP.md) · [研究審查](docs/research_audit.md) · [文獻列表](docs/references.md)

## Phase 2 橫斷面排名

需要已驗證的本機 `740590ab7ad54886d15c` 快照及 PyTorch。可由 `all` 建立資料包、訓練、回放及封裝 Colab 輸入。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ranking.txt
.\.venv\Scripts\python.exe -X utf8 scripts/run_ranking.py all --device auto
```

列出分開的 `build`、`train`、`replay`、`pack-colab` 操作與參數可用 `scripts/run_ranking.py --help`。以 `notebooks/train_ranker_colab.ipynb` 搭配 `artifacts/ml_dataset/ranking_colab_inputs.zip` 可切換到 Colab GPU。回放 Colab 匯出結果時，以 `replay --predictions` 指向匯出的 parquet 並在同目錄保留 `training_diagnostics.json`。

報告只使用 2015–2023 真實開發資料。資料包、OOF 預測與逐筆紀錄可於本機重建。 [Phase 2 報告](artifacts/development/v2_ranking_report.md)
