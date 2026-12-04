# 第一階段 1.5 五檔事件核對

查核區間為 2015-01-01 至 2023-12-31，標的為 2330、2317、2454、2308、2881。使用相同五檔開發期原始快取，套用 [官方事件核對設定](../configs/phase15_five_reviewed.json) 後重新執行資料正規化。原有 24 項阻擋降為 **0**。本次核對涵蓋五檔原始快照的阻擋日期，整體股票池的歷史完整性需依個別快照檢驗。

| 驗證項目 | 結果 |
| --- | --- |
| 開發期交易日 | 2,197 |
| 可用原始價 K 棒／法人籌碼 | 各 10,972 筆 |
| 已入帳公司行動 | 64 筆，其中 7 筆透過本次官方核對明確提供 |
| 特別股事件分流 | 2 筆，普通股帳本無自動股數或現金變化 |
| 已驗證停止交易 | 8 檔日，其中 6 檔日原先列為缺價阻擋 |
| 暖身日缺前收 | 每檔第一個交易日，共 5 筆 |
| 價格指數與含息指數 | 各 2,197 筆 |
| TWSE 2023-12 日 K 交叉比對 | 每檔 21 筆，共 105 筆一致 |
| 剩餘阻擋／資料請求錯誤 | 0／0 |

## 逐筆公司行動

「競價基準」為當日實際採用的價格檔位，「除權息參考價」為 TWSE 報表獨立欄位。引擎使用競價基準、官方漲跌停上下限，價差檢查對應同一市場和日期。現金以元／原股表示，無償股倍率包含原股。表列日期時間為 MOPS 公開時間，現金與新股按各自日期入帳。來源查詢方法列於本頁末。

| 開始日及代號 | 官方行動及公告時間 | 帳本欄位 | 開盤競價基準與限價 |
| --- | --- | --- | --- |
| 2015-09-03／2317 | 除權息。2015-08-13 18:36:11 | 現金 3.80 元，2015-10-07 發放。每千股無償 50 股，新股 2015-11-03 發放上市。 | 82.70，74.40–90.90。報表除權息參考價 82.66。 [TWSE](https://www.twse.com.tw/zh/announcement/ex-right/twt49u-detail.html?2317,20150903) · [新股公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb08?parameters=52858abc88ec4a6ddd930c418cfa2ddafba97c1041962a640d0022af3de80600c049f6438ec158ad8b777853d9c73c245aa5f5601879ecf4c3fb8423fd342ef1fce23bf092429fb6eae1ee1a7d12d414688e5c68814169e1588468888d4d7405aeb537f477d135aaa7cfe6b60d70cfc4) |
| 2015-11-16／2308 | 普通股現金增資。2015-11-09 17:52:27 | 原股東每千股可認購 52.51188706 股，每股 150 元。研究帳戶採不認購、不轉讓，持股倍率 1，現金變化 0。 | 159.50，143.50–175.00。報表除權參考價 158.91。 [TWSE](https://www.twse.com.tw/zh/announcement/ex-right/twt49u-detail.html?2308,20151116) |
| 2016-03-24／2881 | 甲種特別股付費認購。2016-03-17 19:05:19 | 60 元／股，每千普通股可認購 43.97277833 股特別股。策略未認購，普通股帳本維持原股數。 | TWSE 普通股前收 40.00、當日收 39.80、價差 −0.20。 [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20160301&stockNo=2881&response=json) |
| 2016-09-02／2317 | 除權息。2016-08-11 21:17:17 | 現金 4.00 元，2016-10-07 發放。每千股無償 100 股，新股 2016-11-22 上市。 | 75.80，68.30–83.30。報表除權息參考價 75.81。 [TWSE](https://www.twse.com.tw/zh/announcement/ex-right/twt49u-detail.html?2317,20160902) · [新股公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb08?parameters=52858abc88ec4a6ddd930c418cfa2ddafba97c1041962a640d0022af3de80600c049f6438ec158ad8b777853d9c73c245aa5f5601879ecf4c3fb8423fd342ef1fce23bf092429fb6eae1ee1a7d12d414104be3566f03defaf2e84018fb356709aeb537f477d135aaa7cfe6b60d70cfc4) |
| 2018-02-08／2881 | 乙種特別股付費認購。2018-02-01 17:24:20 | 60 元／股，每千普通股可認購 46.15223154 股特別股。策略未認購，普通股帳本維持原股數。 | TWSE 普通股前收 50.20、當日收 50.60、價差 +0.40。 [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20180201&stockNo=2881&response=json) |
| 2018-10-26／2317 | 現金減資。2018-08-13 20:18:44 | 舊股最後交易 10-17、換股名簿基準日 10-25，10-26 每千原股全面換發 800 股及退還 2,000 元。 | 82.60，74.40–90.80。報表恢復買賣參考價 82.62，前收 68.10。 [TWSE 減資報表](https://www.twse.com.tw/rwd/zh/reducation/TWTAUU?startDate=20181026&endDate=20181026&response=json) · [TAIFEX 所引用的 TWSE 公告](https://www.taifex.com.tw/file/taifex/CHINESE/11/attach/2317_20181026.pdf) |
| 2021-09-06／2881 | 資本公積轉增資併現金增資。配股公告 2021-08-20 17:33:33、付費認購補充 2021-08-30 18:48:06 | 原股東每千股無償 100 股，新股 2021-10-29 發放上市。普通股另可按 58.90 元每千股認購 38.12086402 股，研究帳戶不參與該權利。 | 77.10，68.70–84.70。除權參考價 76.33、減除股利參考價 77.09。 [TWSE](https://www.twse.com.tw/zh/announcement/ex-right/twt49u-detail.html?2881,20210906) · [新股公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb09?parameters=52858abc88ec4a6ddd930c418cfa2dda10cbffb803bd7872dc15f8c9bc63091809cfe9fb722cd15deaf27d28301f60f2cb48d915fdc84471c0726a76a1f4eebaf9277cdd65cc2525274d38fcf4b87e26767e77bcc88674ab8a3f400d4f253afd) |
| 2022-09-22／2881 | 資本公積轉增資。2022-09-06 16:50:32 | 每千股無償 50 股，新股 2022-10-31 發放上市。 | 53.80，48.45–59.10。 [TWSE](https://www.twse.com.tw/zh/announcement/ex-right/twt49u-detail.html?2881,20220922) · [新股公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb09?parameters=52858abc88ec4a6ddd930c418cfa2dda10cbffb803bd7872dc15f8c9bc63091809cfe9fb722cd15deaf27d28301f60f2cb48d915fdc84471c0726a76a1f4eebaf9277cdd65cc2525274d38fcf4b87e2654f3634a48e4caae1c9b9501d812c431) |
| 2023-09-04／2881 | 資本公積轉增資。2023-08-18 15:40:21 | 每千股無償 50 股，新股 2023-10-13 發放上市。 | 61.70，55.60–67.80。報表除權參考價 61.71。 [TWSE](https://www.twse.com.tw/zh/announcement/ex-right/twt49u-detail.html?2881,20230904) · [新股公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb09?parameters=52858abc88ec4a6ddd930c418cfa2dda10cbffb803bd7872dc15f8c9bc63091809cfe9fb722cd15deaf27d28301f60f2cb48d915fdc84471c0726a76a1f4eebaf9277cdd65cc2525274d38fcf4b87e262c49d02a9f3d6b536a515ef3f9c50af1) |

2018 年鴻海在停牌區間無進出場，所以 10-25 換股名簿與 10-26 開市前的帳本套用共用同一批原始持股。發行人公告的減資畸零股條款為依舊股最後收盤按比例折現並捨去元以下，股票股利的不足一股亦可有不同的折現規則。畸零款實際獨立支付日期未核定於本次規則資料，未填具體欄位。各經紀商的實際公司行動交割與現金入帳時間仍待驗證。 [MOPS 公告查詢](https://mops.twse.com.tw/mops/#/web/t05st01)

## 停牌與復牌

- **2317 現金減資停牌。** 2018-10-18、10-19、10-22、10-23、10-24、10-25 標為不可交易。TWSE 月報從 10-17 直接跳到 10-26，MOPS 換發計畫確認期間。 [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20181001&stockNo=2317&response=json) · [TAIFEX 證券事件依據](https://www.taifex.com.tw/file/taifex/CHINESE/11/attach/2317_20181026.pdf)
- **2317 重大訊息停牌。** 2016-03-30 停牌、03-31 復牌，復牌前一可交易日 03-29 的官方收盤 83.70。TWSE 復牌日價差欄為 `X0.00`，FinMind 儲存數字 0。該日採 83.70 的盤前基準。 [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20160301&stockNo=2317&response=json) · [TAIFEX 復牌通知](https://www.taifex.com.tw/chinese/11/attach/%E5%85%AC%E5%91%8A%E9%B4%BB%E6%B5%B7%E6%9C%9F%E8%B2%A8%E5%8F%8A%E9%81%B8%E6%93%87%E6%AC%8A%EF%BC%88%E5%A5%91%E7%B4%84%E4%BB%A3%E8%99%9F%EF%BC%9ADH%EF%BC%89%E8%88%87%E9%B4%BB%E6%BA%96%E6%9C%9F%E8%B2%A8%EF%BC%88%E5%A5%91%E7%B4%84%E4%BB%A3%E8%99%9F%EF%BC%9AGC%EF%BC%89%E8%87%AA105%E5%B9%B43%E6%9C%8831%E6%97%A5%E8%B5%B7%E6%81%A2%E5%BE%A9%E4%BA%A4%E6%98%93%E3%80%82.pdf)
- **2454 重大訊息停牌。** 2016-05-13 停牌、05-16 復牌，復牌前一可交易日 05-12 的官方收盤 200.00。TWSE 復牌日價差同樣使用 `X0.00`，該日採 200.00 的盤前基準。兩個復牌日是現有快照唯一用明確 `ignore_spread` 設定的普通日 K。兩筆基準採歷史營業細則的最後交易日收盤作法。 [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20160501&stockNo=2454&response=json) · [歷史營業細則第 58-3 條](https://twse-regulation.twse.com.tw/TW/law/DAT06.aspx?FLCODE=FL007304&FLDATE=20160125&LSER=001)

## 來源與重跑

- 以 [官方設定](../configs/phase15_five_reviewed.json) 重建，日期上限為 `2023-12-31`。報表逐筆驗收與一般下載使用同一正規化流程。

```powershell
.\scripts\run.ps1 download --start 2015-01-01 --end 2023-12-31 --symbols 2330 2317 2454 2308 2881 --reviewed configs/phase15_five_reviewed.json --offline
```

- TWSE `/rwd/zh/exRight/TWT49U` 的 `startDate` 與 `endDate` 都設為指定事件日。詳情 `/rwd/zh/exRight/TWT49UDetail` 使用 `STK_NO` 與 `T1`。TWSE 月報用 `date=YYYYMM01`。歷史報表附帶的最新財報欄位未納入工作區資料、特徵或核對判斷。 [TWSE 除權息報表](https://www.twse.com.tw/zh/announcement/ex-right/twt49u.html) · [TWSE 個股日成交](https://www.twse.com.tw/zh/trading/historical/stock-day.html)
- MOPS 歷史重大訊息以 JSON POST 查詢 `/mops/api/t05st01`，使用 `companyId`、民國 `year`、`month`、`firstDay` 及 `lastDay`。明細使用 `/mops/api/t05st01_detail`，依表列 `enterDate`、`serialNumber`、`companyId` 和 `marketKind` 取得原公告及發言時間。新股公告透過日期範圍及類別查詢 `/mops/api/t146sb10`。 [歷史重大訊息](https://mops.twse.com.tw/mops/#/web/t05st01) · [公告查詢](https://mops.twse.com.tw/mops/#/web/t146sb10)
- TWSE 終止上市查詢用 `/rwd/zh/company/suspendListing?date=20230101&response=json` 驗證回傳民國 112 年資料。錯用 `selectYear` 的單次探測回傳較新生命週期中繼資料，該回應已排除，未寫入資料、快取、設定或特徵。核對流程未下載 2024 年起的行情或法人資料。 [TWSE 終止上市公司](https://www.twse.com.tw/zh/listed/suspend-listing.html)
