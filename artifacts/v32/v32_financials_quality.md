# V3.2a｜季度財報與月營收點時驗收

2015–2023 為 **Dev**，2024–2026-12-03 為 **Post-Phase3 Verification (Semi-OOS)**。

母體 133 檔。季報請求自 2013-Q4 至 2026-Q3，FinMind 有資料 44 檔，MOPS 歷史彙總替補 89 檔。兩來源合計 133 檔、6,715 個財報觀測。其中 0 個有可解析的供應商實際公告日。

月營收在次月 10 日之後第一個 TWSE 交易日生效。季度依 5 月 15 日、8 月 14 日、11 月 14 日及次年 3 月 31 日後首個交易日生效。28xx／58xx／60xx 以 8 月 31 日做 Q2 保守界線。有有效發布日時取兩者較晚。當期缺報不以前一季代補。未取得實際發布日的金控 Q1／Q3，另等到金管會 60 日補報上限之後的首個交易日。

FinMind 綜合損益欄位按單季處理。MOPS Q2／Q3 使用單季欄並保留同份累計欄供對照。Q4 的金額以年報減前九個月，EPS 差額只用於獨立一致性抽查。累計資料以明示期間基準正規化，EPS 若無獨立單季值或固定分母證據則留缺。季比、年比須有對應期資料。EPS 與營益增幅先驗固定截尾至 [-5, 5]，EPS 年增分母至少 0.5。會計欄位不適用時保留 NaN 及觀測遮罩。

FinMind 當前配額沒有覆蓋到的發行人，以 MOPS 官方累計損益彙總補進量綱可確認的欄位。MOPS 累計 EPS 缺少可核定單季分母時保留缺值。實際快取 104 份損益及 308 份月營收彙總。

這批 API 原始資料可能回溯修訂，且部分觀測無原始發布版本。截止規則可防範提早使用期別，逐檔原始發表時間與歷史重編版本仍未驗收。

[證券交易法第 36 條](https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=G0400001&flno=36) · [金管會金控申報令](https://law.fsc.gov.tw/LawContent.aspx?id=GL000473) · [FinMind 綜合損益](https://finmind.github.io/tutor/TaiwanMarket/Fundamental/) · [MOPS 歷史綜合損益表](https://mopsov.twse.com.tw/mops/web/t164sb04)

## MOPS 官方抽查

| 代號 | 期別 | MOPS 單季營業利益（元） | FinMind 同欄 | MOPS EPS | FinMind EPS | 四欄狀態 |
|---|---|---:|---:|---:|---:|---|
| 2330 | 2024-06-30 | 286555542000.0 | 286555542000.0 | 9.56 | 9.56 | matched |
| 2330 | 2024-09-30 | 360766289000.0 | 360766289000.0 | 12.55 | 12.55 | matched |
| 2330 | 2024-12-31 | 425712913000.0 | 425712913000.0 | 14.45 | 14.45 | matched |
| 2317 | 2024-06-30 | 44604463000.0 | 44604463000.0 | 2.53 | 2.53 | matched |
| 2317 | 2024-09-30 | 54771374000.0 | 54771374000.0 | 3.55 | 3.55 | matched |
| 2317 | 2024-12-31 | 64480858000.0 | 64480858000.0 | 3.34 | 3.34 | matched |
| 6147 | 2024-06-30 | 733524000.0 | 733524000.0 | 1.36 | 1.36 | matched |
| 6147 | 2024-09-30 | 899429000.0 | 899429000.0 | 1.32 | 1.32 | matched |
| 6147 | 2024-12-31 | 782859000.0 | 782859000.0 | 1.25 | 1.25 | matched |

## 逐檔覆蓋

| 代號 | 季報來源 | 取得季度 | 最早季 | 最晚季 | 月營收來源與筆數 |
|---|---|---:|---|---|---|
| 1216 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1303 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1476 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1301 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1504 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1326 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1736 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1533 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2881 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2833 | FinMind | 52 | 2013-12-31 | 2026-09-30 | 缺值 0 |
| 2330 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2454 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3673 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2317 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3008 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 4938 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2303 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2498 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3034 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2357 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2308 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2474 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3474 | FinMind | 12 | 2013-12-31 | 2016-09-30 | 缺值 0 |
| 3037 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2356 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2382 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 9938 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2412 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3045 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2002 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2379 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 9904 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 2393 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 8016 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3019 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3227 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 6147 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 3691 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 4966 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 6104 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 5478 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 5347 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 8086 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 155 |
| 5483 | FinMind | 52 | 2013-12-31 | 2026-09-30 | FinMind 154 |
| 1513 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 1565 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 1590 | MOPS | 52 | 2013-12-31 | 2026-09-30 | 缺值 0 |
| 2059 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2105 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2301 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2313 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2328 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2337 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2344 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2345 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2353 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2354 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2368 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2376 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2377 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2383 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2401 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2408 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2421 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2481 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2492 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2603 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2609 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 2618 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3017 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3035 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3059 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3105 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3176 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3189 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3228 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3231 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3260 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3289 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3323 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3324 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3360 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3362 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3374 | MOPS | 51 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3376 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3406 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3443 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3504 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3529 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3661 | MOPS | 52 | 2013-12-31 | 2026-09-30 | 缺值 0 |
| 3693 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3694 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 3711 | MOPS | 34 | 2018-06-30 | 2026-09-30 | MOPS 103 |
| 3715 | MOPS | 17 | 2022-09-30 | 2026-09-30 | MOPS 51 |
| 4721 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 4739 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 4904 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 4908 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 4915 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 4976 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 5269 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 5425 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 5426 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 5439 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6150 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6180 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6182 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6187 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6202 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6220 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6229 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6237 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6239 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6269 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6274 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 6456 | MOPS | 49 | 2013-12-31 | 2026-09-30 | 缺值 0 |
| 6462 | MOPS | 50 | 2013-12-31 | 2026-09-30 | MOPS 151 |
| 6488 | MOPS | 49 | 2014-06-30 | 2026-09-30 | MOPS 146 |
| 6510 | MOPS | 47 | 2014-12-31 | 2026-09-30 | MOPS 142 |
| 6531 | MOPS | 45 | 2015-06-30 | 2026-09-30 | MOPS 143 |
| 6533 | MOPS | 45 | 2015-06-30 | 2026-09-30 | MOPS 139 |
| 6546 | MOPS | 33 | 2015-06-30 | 2026-09-30 | MOPS 111 |
| 6695 | MOPS | 28 | 2017-12-31 | 2026-09-30 | MOPS 100 |
| 6732 | MOPS | 31 | 2018-12-31 | 2026-09-30 | MOPS 106 |
| 8046 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 8054 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 8085 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 8096 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 8210 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 8227 | MOPS | 36 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 8299 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 8358 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |
| 9958 | MOPS | 52 | 2013-12-31 | 2026-09-30 | MOPS 154 |

## 缺漏與待續抓

- financials/1513 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '1513', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/1513 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '1513', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/1565 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '1565', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/1565 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '1565', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/1590 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '1590', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/1590 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '1590', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2059 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2059', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2059 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2059', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2105 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2105', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2105 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2105', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2301 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2301', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2301 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2301', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2313 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2313', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2313 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2313', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2328 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2328', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2328 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2328', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2337 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2337', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2337 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2337', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2344 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2344', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2344 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2344', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2345 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2345', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2345 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2345', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2353 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2353', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2353 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2353', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2354 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2354', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2354 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2354', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2368 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2368', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2368 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2368', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2376 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2376', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2376 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2376', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2377 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2377', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2377 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2377', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2383 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2383', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2383 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2383', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2401 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2401', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2401 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2401', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2408 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2408', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2408 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2408', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2421 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2421', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2421 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2421', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2481 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2481', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2481 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2481', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2492 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2492', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2492 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2492', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2603 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2603', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2603 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2603', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2609 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2609', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2609 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2609', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/2618 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '2618', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/2618 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '2618', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3017 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3017', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3017 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3017', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3035 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3035', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3035 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3035', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3059 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3059', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3059 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3059', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3105 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3105', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3105 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3105', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3176 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3176', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3176 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3176', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3189 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3189', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3189 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3189', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3228 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3228', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3228 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3228', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3231 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3231', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3231 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3231', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3260 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3260', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3260 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3260', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3289 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3289', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3289 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3289', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3323 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3323', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3323 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3323', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3324 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3324', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3324 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3324', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3360 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3360', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3360 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3360', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3362 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3362', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3362 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3362', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3374 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3374', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3374 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3374', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3376 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3376', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3376 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3376', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3406 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3406', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3406 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3406', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3443 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3443', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3443 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3443', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3504 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3504', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3504 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3504', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3529 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3529', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3529 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3529', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3661 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3661', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3661 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3661', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3693 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3693', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3693 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3693', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3694 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3694', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3694 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3694', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3711 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3711', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3711 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3711', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/3715 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '3715', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/3715 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '3715', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/4721 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '4721', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/4721 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '4721', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/4739 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '4739', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/4739 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '4739', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/4904 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '4904', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/4904 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '4904', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/4908 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '4908', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/4908 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '4908', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/4915 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '4915', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/4915 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '4915', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/4976 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '4976', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/4976 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '4976', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/5269 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '5269', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/5269 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '5269', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/5425 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '5425', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/5425 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '5425', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/5426 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '5426', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/5426 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '5426', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/5439 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '5439', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/5439 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '5439', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6150 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6150', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6150 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6150', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6180 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6180', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6180 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6180', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6182 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6182', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6182 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6182', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6187 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6187', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6187 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6187', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6202 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6202', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6202 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6202', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6220 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6220', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6220 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6220', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6229 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6229', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6229 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6229', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6237 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6237', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6237 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6237', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6239 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6239', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6239 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6239', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6269 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6269', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6269 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6269', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6274 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6274', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6274 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6274', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6456 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6456', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6456 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6456', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6462 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6462', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6462 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6462', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6488 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6488', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6488 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6488', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6510 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6510', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6510 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6510', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6531 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6531', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6531 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6531', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6533 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6533', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6533 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6533', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6546 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6546', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6546 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6546', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6695 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6695', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6695 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6695', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/6732 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '6732', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/6732 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '6732', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8046 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8046', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8046 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8046', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8054 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8054', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8054 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8054', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8085 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8085', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8085 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8085', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8096 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8096', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8096 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8096', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8210 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8210', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8210 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8210', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8227 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8227', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8227 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8227', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8299 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8299', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8299 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8299', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/8358 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '8358', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/8358 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '8358', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
- financials/9958 Missing cached request {'dataset': 'TaiwanStockFinancialStatements', 'data_id': '9958', 'start_date': '2013-12-01', 'end_date': '2026-09-30'}
- revenue/9958 Missing cached request {'dataset': 'TaiwanStockMonthRevenue', 'data_id': '9958', 'start_date': '2014-02-01', 'end_date': '2026-12-03'}
