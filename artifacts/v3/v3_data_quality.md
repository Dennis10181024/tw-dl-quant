# V3.1｜市場資料品質與來源查核

股票及指數有 2,904 個交易日，2015-01-05 至 2026-12-03。2015–2023 為 Dev，2024–2026 為 Post-Phase3 Verification (Semi-OOS)。
已取得資料的公司行動、價格與資料契約阻擋 **0** 項。未取得官方零股存檔 **1833** 份。來源缺口阻擋對全期真實零股成交的驗收。官方價回放只處理已取得報價。兩組缺頁狀況見下方，替代價格回放另外標示。

## ETF 與公司行動

日行情取證交所股票日成交資訊。0050 配息除息日與發放日取證交所 ETF 收益分配，另與官方除權息參考價核對。00632R 的同來源清單無配息。

00632R 於 2024-12-11 復牌，7 舊換 1 新。12-03 收盤 3.28，復牌參考價 22.96。退款按 12-04 反分割後單位淨值 22.71 四捨五入至元，12-20 入帳。 [反分割公告](https://www.twse.com.tw/zh/ETFortune/announcement?company=A00005&date=20241210&fund=00632R&seq=1&type=other) · [退款公告](https://www.twse.com.tw/zh/ETFortune/announcement?company=A00005&date=20241205&fund=00632R&seq=1&type=value)

0050 於 2025-06-18 復牌，1 舊換 4 新。06-10 收盤 188.65，復牌參考價 47.16。 [分割公告](https://www.twse.com.tw/zh/ETFortune/announcement?company=A00005&date=20250617&fund=0050&seq=1&type=other)

| 代號 | OHLCV 筆數 | 配息筆數 | 換發筆數 | 換發停牌 |
|---|---|---|---|---|
| 0050 | 2899 | 22 | 1 | 5 |
| 00632R | 2899 | 0 | 1 | 5 |

富邦金 2881 的兩次股票配發對個人一股以下權益以面額 10 元折現，元以下捨去。退款個別入帳日未核定，列為未定日應收，排除於可動用現金。原始 Phase 1–4 action 保持原值。 [2021-09-06 發行人文件](https://www.fubon.com/financialholdings/governance/shareholders/2021_2881_20210611F01_20210511_CH_NOTICE.pdf#page=2) · [2022-09-22 發行人文件](https://www.fubon.com/financialholdings/governance/shareholders/2022_Annual_General_Meeting_Minutes.pdf#page=8)

## TAIFEX 與零股涵蓋

兩欄原始值首度同時可得為 2021-07-01。兩欄通過因果視窗暖機後首日為 2022-04-26。VIX 採 13:45 收盤點位，P/C 採賣權未平倉量除以買權未平倉量的官方百分比。兩者於 t 日盤後使用。
 [TAIFEX 指數專區](https://www.taifex.com.tw/indes/index.aspx) · [未平倉比 OpenAPI](https://openapi.taifex.com.tw/v1/PutCallRatio) · [歷史查詢](https://www.bq888.taifex.com.tw/cht/3/pcRatio)

252 個交易日尾隨視窗、至少 200 筆有效觀測。任一欄或必要暖機缺失時改用 TAIEX 趨勢與 RV20 尾隨百分位。RV20 達 95 百分位可觸發 RED，達 85 百分位可觸發 YELLOW。早期未取得 VIX 的日期保留缺值。
截至末日，最近一段雙欄原始值連續涵蓋自 2026-11-03 起。

2020-10-26 前採盤後零股成交價，之後採兩所公布的第一筆盤中零股成交價。彙總行情沒有首筆成交精確時刻、首筆量、排隊順位與委託簿。交易從前日收盤後決策。 [證交所零股歷史資料](https://wwwc.twse.com.tw/en/trading/historical/twtc7u.html) · [櫃買中心零股交易專區](https://www.tpex.org.tw/zh-tw/mainboard/trading/rules/odd-lot.html)

| 區間 | 交易日 | 有 VIX | 有 P/C | TAIFEX 實用日 | RV20 替補日 | 盤後報價 | 盤中報價 | 有日 K 無零股價 |
|---|---|---|---|---|---|---|---|---|
| Dev | 1216 | 613 | 1216 | 414 | 802 | 7129 | 7899 | 38469 |
| Post-Phase3 Verification (Semi-OOS) | 707 | 707 | 517 | 454 | 253 | 0 | 6171 | 24924 |

| 年份 | 交易日 | 有 VIX | 有 P/C | 雙欄皆有 | TAIFEX 實用日 |
|---|---|---|---|---|---|
| 2015 | 244 | 0 | 244 | 0 | 0 |
| 2016 | 244 | 0 | 244 | 0 | 0 |
| 2017 | 246 | 0 | 246 | 0 | 0 |
| 2018 | 247 | 0 | 247 | 0 | 0 |
| 2019 | 242 | 0 | 242 | 0 | 0 |
| 2020 | 245 | 0 | 245 | 0 | 0 |
| 2021 | 244 | 128 | 244 | 128 | 0 |
| 2022 | 246 | 246 | 246 | 246 | 175 |
| 2023 | 239 | 239 | 239 | 239 | 239 |
| 2024 | 242 | 242 | 242 | 242 | 242 |
| 2025 | 243 | 243 | 212 | 212 | 212 |
| 2026 | 222 | 222 | 63 | 63 | 0 |

TAIFEX 查詢區段缺漏 9 個。兩所未取得的日期與 TAIFEX 缺段清單另存於 v3_coverage.json。證交所部分公開日報回傳 307 存取限制或 HTTP 428。缺檔和日報有檔但個股無成交都不填入官方價。
全域一致代理價的盤後時段取整股收盤，盤中取整股開盤，兩者再獨立加上零股費稅和滑價。這類成交只能用於比較策略，不能驗收實際零股成交。

## 資料指紋

- macro.parquet SHA-256 3764820cd2f4a394d18896f7647796144fda72c34f1994d495fbc9835fbb4604
- etf.parquet SHA-256 e461dc9956e82ff74d2158b8933c69935a468008f9c67ed4cdb57b67f8bcfe6b
- odd.parquet SHA-256 1d8a930f0fe13f8ef4c6d638daf806207b9c322a5368eb34d680d8e07edba34e
