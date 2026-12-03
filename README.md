# 台股深度學習量化交易系統

本專題用相同的訊號、交易成本及資金限制，比較台股波段交易的出場規則。第一階段提供 FinMind 資料管線、事件驅動回測、整筆淨損益標籤及時間切割。模型訓練等公司行動及樣本量驗收後開始。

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

實際報告採 2330 的 2015–2023 年快照，以 2015–2018 年建立初始特徵與 MAE/MFE 分布，績效表衡量 2019–2023 年。2024 年起的行情、特徵及標籤由程式硬性封存。 [開發期回測](artifacts/development/backtest_report.md) · [工作包與驗收](TODO.md)

公開儲存庫保留程式、回測摘要、模擬交易及驗收紀錄。完整的逐日淨值曲線、特徵和標籤 Parquet 由上述指令在本機重建。行情來源為 FinMind，並以 TWSE 公開檔案抽查。 [FinMind 資料授權說明](https://finmind.github.io/Disclaimer/)

## 資料與執行契約

- 時間按台北時間保存。t 日 21:00 盤後確認，最早 t+1 交易日普通市場開盤進場。訊號需要 EMA20 > EMA60、收盤站上 EMA20、低點落在 EMA20 的 0.75 ATR 內、收盤高於當日開盤及前收、五日外資和投信淨買超，以及二十日平均成交金額門檻。證券篩選與檔位參數都在 `configs/phase1.toml`。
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
