# V3.2a｜歷史候選母體與資料品質

2015–2023 標記為 **Dev**。2024–2026-12-03 標記為 **Post-Phase3 Verification (Semi-OOS)**。

驗收 **133 檔**，原始 Phase 3 母體 44 檔，V3.2 新增 **89 檔**。目標至少 120 檔目前已達到。
歷史終止名冊保留 **2 檔**，代號 2833、3474。終止後不再符合排名資格。

擴充候選共 162 檔。排除 73 檔，等待來源／配額或驗收 0 檔。

新增股有 19 檔缺少完整法人來源。可證的行情及公司行動仍入庫，缺少的法人值保持 NaN。

已通過的新增股票中有 25 筆逐事件核對的有償增資。公告網址、原股東現金股利與價格界線見 v32_universe_audit.json。

## 最初可見日與流動性

每個形成年度以第一個 20 交易日窗的最後一日擷取兩所普通股歷史報價。先按官方當日成交金額各取上市 30 檔、上櫃 22 檔候選，移除原 44 檔後計入名次。再以該日及之前合計 20 個交易日的原始成交金額複核日均 5,000 萬元及收盤至少 15 元。入選自下一市場交易日開始生效，較早行情只作已知歷史暖機。

帶日期的交易所原始報價和終止名單用來檢查真正可見的名冊；尾端品質缺漏可能使整檔排除，仍有資料可得性選擇偏差。新 cohort 的 2024 起行情未進入 Phase 3 的 44 檔評估。聯合母體與切分一律保留 Semi-OOS 標記。

| 交易所／錨點 | 取得報價 | 普通股報價 | 通過價格預篩 |
|---|---|---:|---:|
| TPEx/2015-01-30 | 是 | 668 | 511 |
| TPEx/2018-01-29 | 是 | 736 | 564 |
| TPEx/2021-01-29 | 是 | 768 | 606 |
| TPEx/2024-01-29 | 是 | 801 | 731 |
| TWSE/2015-01-30 | 是 | 853 | 588 |
| TWSE/2018-01-29 | 是 | 914 | 656 |
| TWSE/2021-01-29 | 是 | 948 | 707 |
| TWSE/2024-01-29 | 是 | 1002 | 864 |

## 逐檔驗收

| 代號 | 分類 | 進入日期／狀態 | 阻擋數 | 來源、原因或終止日 |
|---|---|---|---:|---|
| 1216 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1303 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1476 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1301 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1504 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1326 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1736 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1533 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2881 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2833 | original_44 | 2015-01-30 | 0 | 2015-10-14 |
| 2330 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2454 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3673 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2317 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3008 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 4938 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2303 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2498 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3034 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2357 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2308 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2474 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3474 | original_44 | 2015-01-30 | 0 | 2016-12-05 |
| 3037 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2356 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2382 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 9938 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2412 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3045 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2002 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2379 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 9904 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 2393 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 8016 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3019 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3227 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 6147 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 3691 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 4966 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 6104 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 5478 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 5347 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 8086 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 5483 | original_44 | 2015-01-30 | 0 | 原始 Phase 3 驗收 |
| 1101 | new_v32 | 2015-01-30／排除 | 7 | 1101 2018-07-26: unresolved corporate action (share change or missing exchange reference) |
| 1314 | new_v32 | 2018-01-29／排除 | 2 | 1314 2019-06-27: unresolved corporate action (share change or missing exchange reference) |
| 1513 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 1519 | new_v32 | 2024-01-29／排除 | 4 | 1519 2024-07-25: corporate announcement references a non-session; check rescheduling |
| 1565 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2903 日，終止 — |
| 1590 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 1597 | new_v32 | 2018-01-29／排除 | 4 | 1597 2018-07-30: unresolved corporate action (share change or missing exchange reference) |
| 2049 | new_v32 | 2021-01-29／排除 | 2 | 2049 2020-08-12: unresolved corporate action (share change or missing exchange reference) |
| 2059 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 2105 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2903 日，終止 — |
| 2301 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 2311 | new_v32 | 2015-01-30／排除 | 12 | 2311 2015-08-10: unresolved corporate action (missing or ambiguous issuer announcement) |
| 2313 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 0 日，終止 — |
| 2325 | new_v32 | 2015-01-30／排除 | 12 | 2325 2015-07-23: unresolved corporate action (missing or ambiguous issuer announcement) |
| 2327 | new_v32 | 2021-01-29／排除 | 19 | 2327 2022-10-31: unresolved corporate action (share change or missing exchange reference) |
| 2328 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 2337 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 2344 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 0 日，終止 — |
| 2345 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2410 日，終止 — |
| 2353 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 4 日，法人 2902 日，終止 — |
| 2354 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 2368 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 2375 | new_v32 | 2021-01-29／排除 | 10 | 2375 2020-08-17: unresolved corporate action (share change or missing exchange reference) |
| 2376 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 808 日，終止 — |
| 2377 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2410 日，終止 — |
| 2383 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 2395 | new_v32 | 2015-01-30／排除 | 3 | 2395 2017-06-30: unresolved corporate action (share change or missing exchange reference) |
| 2401 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 2408 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 2409 | new_v32 | 2015-01-30／排除 | 9 | 2409 2022-10-11: unresolved corporate action (share change or missing exchange reference) |
| 2421 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 2439 | new_v32 | 2018-01-29／排除 | 2 | 2439 2018-12-26: unresolved corporate action (share change or missing exchange reference) |
| 2448 | new_v32 | 2018-01-29／排除 | 11 | 2448 2018-07-18: unresolved corporate action (missing or ambiguous issuer announcement) |
| 2456 | new_v32 | 2015-01-30／排除 | 21 | 2456 2015-07-09: unresolved corporate action (missing or ambiguous issuer announcement) |
| 2458 | new_v32 | 2015-01-30／排除 | 11 | 2458 2018-10-22: unresolved corporate action (share change or missing exchange reference) |
| 2481 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 2492 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2240 日，終止 — |
| 2603 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 2609 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 2610 | new_v32 | 2015-01-30／排除 | 2 | 2610 2026-07-10: corporate announcement references a non-session; check rescheduling |
| 2618 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 2823 | new_v32 | 2015-01-30／排除 | 18 | 2823 2015-08-03: unresolved corporate action (missing or ambiguous issuer announcement) |
| 2882 | new_v32 | 2018-01-29／排除 | 3 | 2882 2018-06-08: unresolved corporate action (share change or missing exchange reference) |
| 2884 | new_v32 | 2021-01-29／排除 | 9 | 2884 2020-07-28: unresolved corporate action (share change or missing exchange reference) |
| 2886 | new_v32 | 2015-01-30／排除 | 6 | 2886 2019-08-09: corporate announcement references a non-session; check rescheduling |
| 2891 | new_v32 | 2018-01-29／排除 | 4 | 2891 2017-10-31: unresolved corporate action (share change or missing exchange reference) |
| 2912 | new_v32 | 2015-01-30／排除 | 3 | 2912 2023-08-03: corporate announcement references a non-session; check rescheduling |
| 3017 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 919 日，終止 — |
| 3026 | new_v32 | 2018-01-29／排除 | 3 | 3026 2017-10-30: unresolved corporate action (share change or missing exchange reference) |
| 3035 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 0 日，終止 — |
| 3036 | new_v32 | 2024-01-29／排除 | 2 | 3036 2023-09-15: published spread implies a different opening reference |
| 3059 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 3081 | new_v32 | 2018-01-29／排除 | 1 | 3081 2026-07-15: unresolved corporate action (share change or missing exchange reference) |
| 3105 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2391 日，終止 — |
| 3152 | new_v32 | 2021-01-29／排除 | 7 | 3152 2026-06-30: unresolved corporate action (share change or missing exchange reference) |
| 3176 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2834 日，終止 — |
| 3178 | new_v32 | 2021-01-29／排除 | 1 | 3178 2025-06-03: published spread implies a different opening reference |
| 3189 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 3228 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 799 日，終止 — |
| 3231 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 3234 | new_v32 | 2015-01-30／排除 | 13 | 3234 2016-09-01: unresolved corporate action (share change or missing exchange reference) |
| 3260 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 3289 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2410 日，終止 — |
| 3293 | new_v32 | 2024-01-29／排除 | 2 | 3293 2024-07-24: corporate announcement references a non-session; check rescheduling |
| 3317 | new_v32 | 2018-01-29／排除 | 3 | 3317 2023-08-24: unresolved corporate action (share change or missing exchange reference) |
| 3323 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1674 日，終止 — |
| 3324 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2410 日，終止 — |
| 3360 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 927 日，終止 — |
| 3362 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 3374 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2409 日，終止 — |
| 3376 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 3406 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 2 日，法人 0 日，終止 — |
| 3443 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 3 日，法人 2410 日，終止 — |
| 3481 | new_v32 | 2024-01-29／排除 | 11 | 3481 2023-08-28: unresolved corporate action (share change or missing exchange reference) |
| 3483 | new_v32 | 2024-01-29／排除 | 1 | 3483 2025-09-09: unresolved corporate action (share change or missing exchange reference) |
| 3490 | new_v32 | 2015-01-30／排除 | 10 | 3490 2016-11-25: unresolved corporate action (share change or missing exchange reference) |
| 3504 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2407 日，終止 — |
| 3529 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 2 日，法人 1676 日，終止 — |
| 3532 | new_v32 | 2018-01-29／排除 | 11 | 3532 2018-09-25: unresolved corporate action (share change or missing exchange reference) |
| 3540 | new_v32 | 2018-01-29／排除 | 1 | 3540 2021-09-22: unresolved corporate action (share change or missing exchange reference) |
| 3545 | new_v32 | 2015-01-30／排除 | 19 | 3545 2015-12-15: unresolved corporate action (share change or missing exchange reference) |
| 3548 | new_v32 | 2024-01-29／排除 | 1 | 3548 2025-09-05: unresolved corporate action (share change or missing exchange reference) |
| 3552 | new_v32 | 2021-01-29／排除 | 4 | 3552 2024-07-25: corporate announcement references a non-session; check rescheduling |
| 3563 | new_v32 | 2018-01-29／排除 | 3 | 3563 2023-11-20: unresolved corporate action (missing or ambiguous issuer announcement) |
| 3658 | new_v32 | 2015-01-30／排除 | 6 | 3658 2015-06-16: unresolved corporate action (missing or ambiguous issuer announcement) |
| 3661 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 3 日，法人 2409 日，終止 — |
| 3662 | new_v32 | 2015-01-30／排除 | 228 | 3662 2015-07-30: unresolved corporate action (missing or ambiguous issuer announcement) |
| 3680 | new_v32 | 2021-01-29／排除 | 1 | 3680 2021-03-11: unresolved corporate action (cash amount disagreement) |
| 3693 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 3694 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 3702 | new_v32 | 2015-01-30／排除 | 12 | 3702 2018-10-01: unresolved corporate action (share change or missing exchange reference) |
| 3711 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 3715 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 4432 | new_v32 | —／排除 | 1 | 未通過收盤 15 元、20 日均額 5,000 萬元或近 20 交易日缺價 |
| 4721 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2407 日，終止 — |
| 4739 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 4743 | new_v32 | 2021-01-29／排除 | 3 | 4743 2023-06-16: unresolved corporate action (share change or missing exchange reference) |
| 4763 | new_v32 | 2024-01-29／排除 | 10 | 4763 2023-10-03: unresolved corporate action (share change or missing exchange reference) |
| 4904 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2902 日，終止 — |
| 4908 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 4915 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2903 日，終止 — |
| 4919 | new_v32 | 2018-01-29／排除 | 1 | 4919 2019-11-29: published spread implies a different opening reference |
| 4947 | new_v32 | 2015-01-30／排除 | 10 | 4947 2015-08-11: unresolved corporate action (missing or ambiguous issuer announcement) |
| 4961 | new_v32 | 2021-01-29／排除 | 9 | 4961 2023-09-18: unresolved corporate action (share change or missing exchange reference) |
| 4968 | new_v32 | 2024-01-29／排除 | 2 | 4968 2026-07-10: corporate announcement references a non-session; check rescheduling |
| 4976 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 5223 | new_v32 | 2021-01-29／排除 | 6 | 5223 2025-05-08: published spread implies a different opening reference |
| 5264 | new_v32 | 2018-01-29／排除 | 7 | 5264 2020-08-14: published spread implies a different opening reference |
| 5269 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 2 日，法人 1649 日，終止 — |
| 5274 | new_v32 | 2024-01-29／排除 | 1 | 5274 2026-07-07: unresolved corporate action (share change or missing exchange reference) |
| 5351 | new_v32 | 2015-01-30／排除 | 11 | 5351 2020-09-28: unresolved corporate action (share change or missing exchange reference) |
| 5425 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 5426 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 945 日，終止 — |
| 5439 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 5466 | new_v32 | —／排除 | 1 | 未通過收盤 15 元、20 日均額 5,000 萬元或近 20 交易日缺價 |
| 5474 | new_v32 | 2015-01-30／排除 | 1 | 5474 2021-08-20: unresolved corporate action (share change or missing exchange reference) |
| 5505 | new_v32 | 2015-01-30／排除 | 43 | 5505 2015-05-14: missing raw bar without verified status |
| 5871 | new_v32 | 2018-01-29／排除 | 10 | 5871 2018-07-31: unresolved corporate action (share change or missing exchange reference) |
| 6121 | new_v32 | 2015-01-30／排除 | 12 | 6121 2017-09-28: unresolved corporate action (share change or missing exchange reference) |
| 6123 | new_v32 | 2018-01-29／排除 | 2 | 6123 2017-08-02: unresolved corporate action (share change or missing exchange reference) |
| 6138 | new_v32 | 2018-01-29／排除 | 8 | 6138 2018-10-01: unresolved corporate action (share change or missing exchange reference) |
| 6150 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1673 日，終止 — |
| 6176 | new_v32 | 2018-01-29／排除 | 9 | 6176 2026-08-24: unresolved corporate action (share change or missing exchange reference) |
| 6180 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2408 日，終止 — |
| 6182 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2410 日，終止 — |
| 6187 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 6202 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2408 日，終止 — |
| 6220 | new_v32 | 2015-02-02／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 6229 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 929 日，終止 — |
| 6237 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1649 日，終止 — |
| 6239 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 6244 | new_v32 | 2015-01-30／排除 | 10 | 6244 2020-09-28: unresolved corporate action (share change or missing exchange reference) |
| 6269 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2273 日，終止 — |
| 6274 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 6279 | new_v32 | 2021-01-29／排除 | 3 | 6279 2020-08-24: unresolved corporate action (share change or missing exchange reference) |
| 6290 | new_v32 | 2018-01-29／排除 | 2 | 6290 2024-07-24: corporate announcement references a non-session; check rescheduling |
| 6415 | new_v32 | 2021-01-29／排除 | 6 | 6415 2022-07-06: missing raw bar without verified status |
| 6456 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 2410 日，終止 — |
| 6462 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 946 日，終止 — |
| 6488 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2391 日，終止 — |
| 6510 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 6531 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 6533 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |
| 6546 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 6643 | new_v32 | 2024-01-29／排除 | 2 | 6643 2023-07-13: unresolved corporate action (share change or missing exchange reference) |
| 6669 | new_v32 | 2024-01-29／排除 | 1 | 6669 2026-09-02: unresolved corporate action (share change or missing exchange reference) |
| 6695 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 945 日，終止 — |
| 6732 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 8044 | new_v32 | 2015-01-30／排除 | 3 | 8044 2015-08-25: unresolved corporate action (share change or missing exchange reference) |
| 8046 | new_v32 | 2021-02-01／通過 | 0 | 官方 OHLCV 對照 1 日，法人 1676 日，終止 — |
| 8054 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 8069 | new_v32 | 2024-01-29／排除 | 2 | 8069 2024-07-25: corporate announcement references a non-session; check rescheduling |
| 8085 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 8096 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 796 日，終止 — |
| 8109 | new_v32 | 2015-01-30／排除 | 2 | 8109 2017-07-03: unresolved corporate action (share change or missing exchange reference) |
| 8150 | new_v32 | 2015-01-30／排除 | 11 | 8150 2018-10-18: unresolved corporate action (share change or missing exchange reference) |
| 8210 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 8227 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 947 日，終止 — |
| 8299 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2410 日，終止 — |
| 8358 | new_v32 | 2018-01-30／通過 | 0 | 官方 OHLCV 對照 2 日，法人 2410 日，終止 — |
| 8924 | new_v32 | 2018-01-29／排除 | 9 | 8924 2018-08-27: unresolved corporate action (share change or missing exchange reference) |
| 9958 | new_v32 | 2024-01-30／通過 | 0 | 官方 OHLCV 對照 1 日，法人 0 日，終止 — |

完整逐檔阻擋列表與錨點見 v32_universe_audit.json。開盤參考價依官方除權息資料或已核對前收，現金股利仍要核對發行人金額及支付日。有償增資經兩所歷史公告與發行人資料對照，回放依未認購處理，已核對的同日現金股利照常入帳。缺法人或財報仍保留缺值記號。

來源續跑狀態。Local FinMind hourly quota exhausted. Cached requests can be resumed.。已完成的逐股 Parquet 與原始回應可重用。

## 排名資料包

48,183 筆特徵，45,179 筆有效標籤。其中新增股標籤 24,302 筆。60 個交易日持有，以前收訊號次日與第 61 日的開盤評估，同日可成交股票等權均值為超額基準。開發期標籤於 2023 年底截斷。

投信因子以完整的尾隨 20／60 個交易日加總淨買超並除以該期間平均原始成交量。同向欄位取同號外資及投信 20 日合計，其餘已觀測的異向取零，再於同日做橫截面排名。四個總經欄位由訓練折的唯一訊號日期估計尺度，須經 fold_features 套用。

| 年度 | 分段 | 訓練 | 驗證 | 可預測 | 新增股驗證 |
|---|---|---:|---:|---:|---:|
| 2019 | Dev | 6702 | 2704 | 3608 | 1208 |
| 2020 | Dev | 10299 | 2735 | 3602 | 1238 |
| 2021 | Dev | 13966 | 3539 | 4737 | 2010 |
| 2022 | Dev | 18053 | 3638 | 4827 | 2109 |
| 2023 | Dev | 22877 | 3560 | 4750 | 2049 |
| 2024 | Post-Phase3 Verification (Semi-OOS) | 27623 | 4446 | 6014 | 2973 |
| 2025 | Post-Phase3 Verification (Semi-OOS) | 31711 | 4817 | 6364 | 3285 |
| 2026 | Post-Phase3 Verification (Semi-OOS) | 37957 | 4141 | 5745 | 2808 |

執行 scripts/run_v32.py 的 collect-universe、collect-fundamentals、collect-mops-archive 後以 build 重建。行情、發行人原始快取及本機 NPZ 與輸出指紋分開保存。
