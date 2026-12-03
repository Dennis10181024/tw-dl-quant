# 第一階段研究審查

查核日期為 2026-12-03（台北時間）。查核涵蓋任務書列出的研究方向、TWSE／TPEx 制度、FinMind 介面及七個公開程式庫。工作區初始為空，未找到 `docs/research_plan.txt` 或可替代的 Gemini 原始報告。下表校驗任務書列出的方向及容易混淆的說法，原報告的逐句確認列為待辦。文獻、版本及程式對應見 [研究文獻](references.md)。

## 已查核的市場規則

| 項目 | 查核結果與實作依據 |
| --- | --- |
| 歷史漲跌幅 | 台股普通股一般漲跌幅從 2015-06-01 起由 7% 調至 10%。基準採當市開盤競價基準。通常向價格區間內取合法檔位，例如基準 40.60、10% 時為 36.55 到 44.65。比例幅度小於最低一檔時依第 63 條採最小升降單位，並遵守價格下限。一般初次上市普通股首五個交易日有例外，上櫃轉上市另有規定。 [TWSE 放寬說明](https://www.twse.com.tw/staticFiles/news/event/event_download_201504021124_03.pdf#page=2) · [TPEx 放寬說明](https://www.tpex.org.tw/zh-tw/mainboard/trading/rules/fluctuation-limit.html) · [歷史條文](https://twse-regulation.twse.com.tw/TW/law/DAT06.aspx?FLCODE=FL007304&FLDATE=20160125&LSER=001) · [TWSE 計算示例](https://accessibility.twse.com.tw/zh/products/system/trading.html) |
| 股票升降單位 | 開發期間普通股分段為未滿 10 元用 0.01、10 至未滿 50 用 0.05、50 至未滿 100 用 0.10、100 至未滿 500 用 0.50、500 至未滿 1,000 用 1、1,000 以上用 5 元。2026-11-18 公告的 TWSE 第 62 條改為 500 元以上 1 元，新制生效日為 2027-07-05。ETF 有自己的檔位與商品規則。 [TWSE 歷史條文](https://twse-regulation.twse.com.tw/TW/law/DAT06.aspx?FLCODE=FL007304&FLDATE=20160125&LSER=001) · [TWSE 新制生效公告](https://twse-regulation.twse.com.tw/tw/law/DOC01_print.aspx?FLCODE=FL007304&FLNO=62) · [TPEx 普通交易](https://www.tpex.org.tw/zh-tw/mainboard/trading/rules/system.html) |
| 手續費與稅 | 普通股一般賣出證交稅為 0.3%。經紀商可訂費率、折讓及每筆最低費用，費率超過 0.1425% 有事前通知要求。模擬採用的最低費、滑價、費用取整及成本敏感度都屬工程設定。日 K 風控可能出現進場當天停損，使用一般稅率是保守假設，當沖優惠有產品、日期和交易資格條件。 [證券交易稅條例](https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=G0340078) · [TWSE 第 94 條](https://twse-regulation.twse.com.tw/tw/law/DOC01.aspx?FLCODE=FL007304&FLNO=94) |
| 整股與零股 | 普通交易股票 1,000 股為一交易單位。歷史盤中零股自 2020-10-26 實施，開發期間首撮為 09:10。以普通市場日 K 的 09:00 開盤價撮合零股會造成制度錯配。分批應符合成交單位，換股後產生的零股需要獨立價格、處置或保留紀錄。 [TWSE 第 59-1 條](https://twse-regulation.twse.com.tw/TW/law/DAT0202_print.aspx?FLCODE=FL007304&LCC=2&LCNOS=++54+++) · [TWSE 零股上線公告](https://www.twse.com.tw/staticFiles/news/news/tsecnews/ff80808174fce5b30175491747fc0129.pdf) |
| 停牌、停市與撮合 | 市場開休市日、個股暫停、分盤交易及未成交要分別處理。09:00 開盤成交是回放模型，日 K 只給開高低收，無法復原到價順序、可成交量或排隊。漲停開盤拒買及跌停賣單延後是保守假設，不能由全日高低價預先判斷開盤能否成交。TP 與 SL 都觸及時取保守順序，跳空停損依開盤和執行限制，收盤計算的移動停損自次日生效。 [TWSE 歷年開休市](https://www.twse.com.tw/zh/trading/holiday.html) · [TWSE／TPEx 停牌揭露機制](https://investoredu.twse.com.tw/FileSystem/eBook/13_%E8%A8%8A%E6%81%AF%E9%9D%A2%E6%9A%AB%E5%81%9C%E4%BA%A4%E6%98%93%E6%A9%9F%E5%88%B6%E7%AF%87.pdf#page=7) |
| 公司行動 | 除權息交易日的開盤競價基準及漲跌停可能與前收不同。現金股利參考價調整、應收確認與發放日現金入帳是不同事件。股數變更依實際換股條件及生效日。TWSE TWT49U 公告有參考價、競價基準及限價，也明列部分併案減資、分割不含於該表。減資退款、權利認購、併購、畸零股待個案資料與規則驗證。 [TWSE 除權息結果](https://wwwc.twse.com.tw/zh/announcement/ex-right/twt49u.html) · [公開資訊觀測站](https://mops.twse.com.tw/) · [TPEx 歷史除權息參考價](https://www.tpex.org.tw/zh-tw/announce/market/ex/cal/historical.html) · [TPEx 減資恢復交易](https://www.tpex.org.tw/zh-tw/announce/market/reduction/reference.html) |

## 資料來源、時間與交叉比對

FinMind v4 提供 `GET /data`，參數為 `dataset`、個股 `data_id` 及日期範圍。文件列匿名 300 次／小時及免費 Token 600 次／小時，配額超出可能回 HTTP 402。Token 應放在 Bearer 標頭，原始回應保存時應排除憑證。以下時間為供應商表列更新時間，歷史資料修訂與實際何時可得仍需獨立驗證，盤後策略應預留延遲並拒用超過 cutoff 的資料。 [FinMind API 與資料字典](https://finmind.github.io/llms-full.txt) · [FinMind SDK API 原始碼](https://github.com/FinMind/FinMind/blob/master/FinMind/data/finmind_api.py)

| 目的 | FinMind 文件查核 | 交叉比對或已知限制 |
| --- | --- | --- |
| 日 K 與成交量值 | `TaiwanStockPrice` 提供 `open/max/min/close`、`Trading_Volume`（股）及 `Trading_money`，表列 17:30 更新。四價為 0 是交易所未公告成交價格的表示，成交量可能仍大於 0。 | 對照 TWSE 歷史月檔相同市場、日期與欄位。零價或缺價保持不可成交。興櫃 `open` 有不同定義。 [TWSE 個股歷史成交](https://accessibility.twse.com.tw/zh/trading/historical/stock-day.html) |
| 法人籌碼 | `TaiwanStockInstitutionalInvestorsBuySell` 提供個股、日期、分類與買賣股數，表列 20:00 更新。保留 `Foreign_Investor` 與 `Investment_Trust`。開發期間的上市櫃自營商總值應對照 `Dealer_self` 與 `Dealer_Hedging`，舊日期的 `Dealer` 是另一種表示。 | 空欄持續為缺值。外資自營商是另列分類，須和證交所報表使用同一口徑。 [TWSE T86 歷史報表](https://wwwc.twse.com.tw/zh/trading/foreign/t86.html) |
| 原價、還原價與公司行動 | `TaiwanStockPriceAdj` 從最新交易日反向調整，無報價日會沿用舊 OHLC。另有股利政策、除權息結果、減資恢復交易參考價、分割與面額變更資料表。 | 原價用於成交、檔位及可交易性。特徵採可追溯的當時尺度，或用已生效事件對原價建立因果一致的特徵。參考價由官方事件比對，公告與生效時點分別追溯。 [FinMind 股價及公司行動資料字典](https://finmind.github.io/llms-full.txt) |
| 大盤與交易日 | `TaiwanStockTotalReturnIndex` 的 `data_id=TAIEX`、`price` 為加權報酬指數，表列 16:50 更新。`TaiwanStockTradingDate` 提供日期。 | 大盤含息基準按同一回測期間對齊，以指數報酬衡量。基準不具股票成交、成本或部位勝率的語義。 [TWSE 發行量加權股價報酬指數](https://wwwc.twse.com.tw/zh/indices/taiex/mfi94u.html) · [TWSE 價格指數歷史資料](https://wwwc.twse.com.tw/zh/indices/taiex/mi-5min-hist.html) |
| 盤前參考與限價 | `TaiwanStockPriceLimit` 文件列 `reference_price`、`limit_up`、`limit_down`，18:00 整理。該表反映交易所已用於當日的盤前規則，資料供應商的更新時刻屬於事後取得。2026-10-31 公告歷史值改採交易所公布資料。 | 官方文字版把單股列為免費，中文技術文件卻標示 Backer／Sponsor。需以實際回應確認可用性，抽樣核對交易所限價與檔位。 [資料字典](https://finmind.github.io/llms-full.txt) · [技術面文件](https://finmind.github.io/tutor/TaiwanMarket/Technical/) · [更新公告](https://finmind.github.io/WhatIsNew/) |
| 暫停與恢復 | `TaiwanStockSuspended` 文件列自 2011-10-06 起，含個股、停牌日期時間、恢復日期時間，方案標示 Backer／Sponsor。 | 匯入公開公告時區分盤前已知、盤中暫停、全天停牌及恢復時間。日 K 若缺時間資訊，無法回復當日開盤和盤中可成交時段。 [FinMind 暫停交易資料品質報告](https://finmind.github.io/DataQuality/TaiwanStockSuspended/) · [TWSE 公告說明](https://investoredu.twse.com.tw/FileSystem/eBook/13_%E8%A8%8A%E6%81%AF%E9%9D%A2%E6%9A%AB%E5%81%9C%E4%BA%A4%E6%98%93%E6%A9%9F%E5%88%B6%E7%AF%87.pdf#page=7) |
| 歷史股票池 | `TaiwanStockInfo` 可有同個代號多個板別，最後一筆可能配當下日期。 `TaiwanStockDelisting` 提供日期、代號及名稱。 | 需有掛牌及終止區間、板別異動、當時公告、停牌與恢復交易事件。缺價不能判定事件類型。五檔固定樣本只適用於介面除錯與有限開發結果，存在樣本選擇及倖存者偏差。 [TPEx 終止上櫃](https://www.tpex.org.tw/zh-tw/mainboard/listed/delisted.html) · [TWSE 暫停／恢復公告說明](https://investoredu.twse.com.tw/FileSystem/eBook/13_%E8%A8%8A%E6%81%AF%E9%9D%A2%E6%9A%AB%E5%81%9C%E4%BA%A4%E6%98%93%E6%A9%9F%E5%88%B6%E7%AF%87.pdf#page=7) |

這份查核驗證資料字典及官方報表位置。開發資料的實際下載、逐筆對照、缺值和資料版本應以當次執行紀錄為準。

## 開源資源選擇

下表的相容性是專案宣告或可見版本的相容範圍。各參考套件的 Windows 安裝與執行仍需個別驗證。維護訊號列出可辨識的發布版本或儲存庫活動。

| 資源 | 授權、維護與相容性 | 程式碼查核與本階段決策 |
| --- | --- | --- |
| FinMind | SDK 程式碼 Apache-2.0，PyPI 可見 2.1.4 在 2026-11-27 發布，宣告 Python 3.8+。市場資料另受服務條款及資訊授權約束。 | SDK 使用 Session 及 Bearer 標頭。直接用官方 REST 介面，以保留原始回應、日期片段與可測試的下載行為，並減少 SDK 相依。 [SDK](https://github.com/FinMind/FinMind/blob/master/FinMind/data/finmind_api.py) · [授權](https://github.com/FinMind/FinMind/blob/master/LICENSE) · [封裝設定](https://github.com/FinMind/FinMind/blob/master/pyproject.toml) · [發布](https://pypi.org/project/finmind/) · [在地資料使用條款](https://finmind.github.io/llms-full.txt) |
| Qlib | MIT，在 2026-11-04 有 GitHub push，README 列 Python 3.8–3.12。多模型批次腳本有 Linux 限制。 | `check_transform_proc` 將 fit 日期注入處理器，可借鏡訓練範圍隔離。它的示範資料、標籤和撮合仍須重新接上台股資料與制度。參考工作流。 [資料處理原始碼](https://github.com/microsoft/qlib/blob/main/qlib/contrib/data/handler.py) · [授權與安裝](https://github.com/microsoft/qlib) · [維護資訊](https://api.github.com/repos/microsoft/qlib) |
| RiskLabAI.py | BSD-3-Clause，3.2.0 可見於 2026-10-02 發布，該版要求 Python 3.12 以上、3.15 以下。 | `triple_barrier` 以收盤序列與側向報酬找首次觸及。可核對抽象標籤定義，無從用該介面得出台股日內停損成交、鎖死或部分成交。同一交易核心負責本系統的候選交易標籤。 [標籤原始碼](https://github.com/RiskLabAI/RiskLabAI.py/blob/main/RiskLabAI/data/labeling/labeling.py) · [授權](https://github.com/RiskLabAI/RiskLabAI.py/blob/main/LICENSE) · [發布及支援](https://pypi.org/project/RiskLabAI/3.2.0/) |
| QuantStats | Apache-2.0，在 2026-11-02 有 GitHub push，封裝要求 Python 3.10+。 | `win_rate` 的觀測值是獲利期間，依 daily return 計算會成為獲利日比例。績效公式可供交叉驗算，完整部位勝率需用合併的交易帳本。 [統計原始碼](https://github.com/ranaroussi/quantstats/blob/main/quantstats/stats.py) · [封裝設定](https://github.com/ranaroussi/quantstats/blob/main/pyproject.toml) · [維護資訊](https://api.github.com/repos/ranaroussi/quantstats) |
| backtesting.py | AGPL-3.0，0.6.6 更新日為 2026-07-22，封裝要求 Python 3.9+。 | 核心預設以次棒開盤處理市價單，也可開啟收盤成交。基礎 `Backtest` 以單份 OHLCV 和部位為主。參考訂單處理順序，由本系統實作多股票共用資金、台股規則及合併交易。 [撮合原始碼](https://github.com/kernc/backtesting.py/blob/master/backtesting/backtesting.py) · [套件設定](https://github.com/kernc/backtesting.py/blob/master/setup.py) · [授權](https://github.com/kernc/backtesting.py/blob/master/LICENSE.md) · [開發紀錄](https://github.com/kernc/backtesting.py/blob/master/CHANGELOG.md) |
| vectorbt | Apache-2.0 加 Commons Clause，附商業銷售限制。版本頁顯示 2026 年 11 月仍有更新。主分支設定 Python 3.11 以上、3.15 以下，另有 Numba 等相依。 | `from_signals` 提醒收盤訊號須位移，且每標的每根 K 棒至多一單。可參考現金池與統計設計，TP1、TP2 與停損的日內順序需要自己的明確規則。 [組合引擎](https://github.com/polakowo/vectorbt/blob/master/vectorbt/portfolio/base.py) · [授權](https://github.com/polakowo/vectorbt/blob/master/LICENSE.md) · [封裝](https://github.com/polakowo/vectorbt/blob/master/pyproject.toml) · [版本](https://github.com/polakowo/vectorbt/releases) |
| locuslab/TCN | MIT；主分支可見最後 commit 為 2022-03-28。README 指 PyTorch 1.0.0+、建議 1.3.0 以上，這項聲明早於目前 GPU 與執行環境。 | `Chomp1d` 為卷積移除尾端 padding，程式具有因果擴張卷積及 residual block。後續以現行 PyTorch 重寫精簡模型，檢查輸入位移、感受野與 padding，另測 GPU。 [TCN 原始碼](https://github.com/locuslab/TCN/blob/master/TCN/tcn.py) · [授權與相容性聲明](https://github.com/locuslab/TCN) · [提交紀錄](https://github.com/locuslab/TCN/commits/master/) |

## 策略假設與校準邊界

| 分類 | 可採用內容與限制 |
| --- | --- |
| A．方法依據 | ATR 取 `max(high−low, abs(high−previous_close), abs(low−previous_close))` 的移動統計衡量波動。RSI、EMA、Triple-Barrier、Meta-Labeling 與 Purging 提供量測或實驗方法。波動指標及文獻均未給出本策略參數的最佳解。 |
| B．任務書假設 | EMA20／EMA60 搭配回檔、止跌與外資／投信確認，是規則基準。法人買超背後有異質交易原因，應在相同成本、期間和資金限制下比較有／無法人訊號的增量。 |
| C．僅開發資料校準 | ATR 倍數、回檔幅度、籌碼門檻、曝險、持有日數、分批比例與模型置信門檻。MAE／MFE 應預先固定樣本納入及觀測期，讓每個候選都採同一參考成交及設限規則，並追蹤因停牌或期間截止而截尾的樣本。若以原 Exit A 的實際持有期量測，結果是該規則所截尾的風險描述，數值不可視作無條件未來分布。 |
| D．工程假設 | 日 K 內部順序、未成交政策、滑價、最低費、每單風險預算、現金可用、零股範圍與費用取整。需記錄出場受限、跳空、停牌、流動性不足及假設改動對結果的影響。 |

## 待驗證事項

- 缺 Gemini 原文，無法把上面任何差異歸為該報告的具體錯誤。待補文件後逐項核對公式、資料範圍、文獻轉述及制度日期。
- Wu 等人的研究是期貨訊號過濾，Fischer 與 Krauß 是美股分類實驗。各自市場的模型結果不足以支持台股現股的勝率或扣成本績效。現有證據也不足以認定多段停利、拖尾或法人確認可以提高正期望。 [Wu 等人正式卷期](https://doi.org/10.1016/j.eswa.2025.128785) · [Fischer 與 Krauß](https://doi.org/10.1016/j.ejor.2017.11.054)
- 五檔樣本中個別的公司行動、暫停／恢復交易、參考價及實際發布時點仍需核對。這些會影響股票池、收益、可成交性或能否開始訓練。
- 開發資料為 2015–2023，2015–2018 為起始訓練，2019–2023 作為往前驗證。2024 年起保留。下一輪先鎖定策略與成本，獨立保全設定和資料版本，依實際標籤結束時間清除重疊，再用不同開發期估算模型校準、門檻及隨機篩選對照。
