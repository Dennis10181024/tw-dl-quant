# Phase 1.5 擴大股票池事件核對

本次使用 2015–2023 年歷史公告、逐月成交資料和除權息報表核對指定異常。機器可讀的覆核資料為 [phase15_expanded_reviewed.json](../configs/phase15_expanded_reviewed.json)。目前共確認 6 個復牌盤前基準、18 筆股票停牌日、3 筆颱風除息順延以及 2 筆公司行動。覆核範圍為指定事件，完整股票池是否符合研究資料門檻需以正規化報告判定。

## 公告停牌與復牌

六次復牌的 TWSE 個股月檔均記載 `X0.00`。MOPS 復牌公告給出開始恢復交易的日期。依歷史營業細則第 58 條之 3，復牌日採最近一次可交易的官方收盤價為盤前基準。覆核只針對表列股票與交易日略過價差欄反推，TWSE 原始開高低收仍用於成交與價格限制檢查。2498 於 2017-09-22 的開高低收均為 76.20，等於由 69.30 所得的合法漲停價，日線整日鎖住漲停。 [TWSE 歷史營業細則](https://twse-regulation.twse.com.tw/TW/law/DAT06.aspx?FLCODE=FL007304&FLDATE=20160125&LSER=001) · [MOPS 歷史重大訊息](https://mops.twse.com.tw/mops/#/web/t05st01) · [TWSE 可成復牌新聞稿](https://www.twse.com.tw/staticFiles/news/news/tsecnews/ff80808171e8274501740111780a0c3c.pdf)

| 股票 | 上一交易日 | 停牌日 | 復牌日 | 盤前基準 | MOPS 明細識別及發言時間 | 月報 |
| --- | --- | --- | --- | --- | --- | --- |
| 1216 | 2017-07-26 | 2017-07-27 | 2017-07-28 | 60.50 | `1216,1060727,3,sii` 19:41:36 | [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20170701&stockNo=1216&response=json) |
| 2498 | 2017-09-20 | 2017-09-21 | 2017-09-22 | 69.30 | `2498,1060921,3,sii` 17:08:44 | [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20170901&stockNo=2498&response=json) |
| 2303 | 2018-06-28 | 2018-06-29 | 2018-07-02 | 16.95 | `2303,1070629,5,sii` 18:03:13 | [TWSE 月檔1](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20180601&stockNo=2303&response=json) · [TWSE 月檔2](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20180701&stockNo=2303&response=json) |
| 4938 | 2020-08-12 | 2020-08-13 | 2020-08-14 | 62.10 | `4938,1090813,2,sii` 18:27:31 | [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20200801&stockNo=4938&response=json) |
| 2474 | 2020-08-17 | 2020-08-18 | 2020-08-19 | 206.00 | `2474,1090818,4,sii` 19:29:22 | [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20200801&stockNo=2474&response=json) |
| 3037 | 2022-02-21 | 2022-02-22 | 2022-02-23 | 237.50 | `3037,1110222,4,sii` 18:23:55 | [TWSE 月檔](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20220201&stockNo=3037&response=json) |

## 颱風休市與除息順延

TWSE 的除權息結果表保留原排定日，交易所休市處理方式規定移至下一營業日，並保留原公告的開盤競價基準與漲跌停價。每組覆核都以原日 TWT49U 及下一營業日個股行情相互驗證。現金股利及發放日分別核對發行人公告。 [TWSE 休市處理方式](https://www.twse.com.tw/zh/about/suspended_faq.html) · [2023-08-03 TWSE 卡努颱風休市新聞稿](https://investoredu.twse.com.tw/FileSystem/FileUpload/be0109d1-76a0-4412-a00d-58a88c6e1714.pdf) · [2015 證券商業同業公會年報](https://en.twsa.org.tw/doc/2015%20TSA%20Annual%20Report.pdf#page=12)

| 股票 | 原排定除息 | 生效交易日 | 盤前基準 | 合法價格區間 | 每股現金 | 發放日 | 發行人資料 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2439 | 2015-07-10 | 2015-07-13 | 62.00 | 55.80–68.10 | 4.80254367 | 2015-07-31 | [發行人公告](https://mopsov.twse.com.tw/mops/web/ajax_t108sb22?parameters=8d8d3b5fa25c077645dea804b3452cbaa6f3e7c368f122d0ee991ed86e9ac89da947c8bbbf1ffbc601cb76736e9e5e79482edc8fafbb7395009b24ba43295240d47df8ea420867d8ff8cd17207e575d1aa135db8155966038bdaa41d7df2959558eae042143b2a1d975dee7a76d9a799) |
| 1216 | 2023-08-03 | 2023-08-04 | 73.10 | 65.80–80.30 | 3.15 | 2023-09-08 | [發行人公告](https://mopsov.twse.com.tw/mops/web/ajax_t108sb22?parameters=3a8038396c50a92e8d3f94721d19179ea6f3e7c368f122d0ee991ed86e9ac89da947c8bbbf1ffbc601cb76736e9e5e79482edc8fafbb7395009b24ba43295240d47df8ea420867d8ff8cd17207e575d11282ebbe5e4675e97e73ae8bfdcb4fae913075014c8bd7313ae004356fd9e23b) |
| 9938 | 2023-08-03 | 2023-08-04 | 53.80 | 48.45–59.10 | 2.50 | 2023-08-30 | [發行人公告](https://mopsov.twse.com.tw/mops/web/ajax_t108sb22?parameters=c7e4212f233dde38b8d36781ad690482a6f3e7c368f122d0ee991ed86e9ac89da947c8bbbf1ffbc601cb76736e9e5e79482edc8fafbb7395009b24ba43295240d47df8ea420867d8ff8cd17207e575d11282ebbe5e4675e97e73ae8bfdcb4faec9d07921a4b59649bab340fe1bddb09a) |

## 1216 的 2015 年混合股利

2015-08-06 同時除權息，盤前基準 53.50，區間 48.15–58.80。每股現金 1.40 元於 2015-09-10 發放，每千股無償配發 40 股，增資新股於 2015-09-25 劃撥並上市。除權息基準日公告為 2015-07-15 15:05:28，MOPS 明細 `(1216,1040715,1,sii)`。 [TWSE 除權息表](https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=20150806&endDate=20150806&response=json) · [TWSE 配股細目](https://www.twse.com.tw/rwd/zh/exRight/TWT49UDetail?STK_NO=1216&T1=20150806&response=json) · [MOPS 新股交付與上市公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb08?parameters=32b138d25ee38c00fbf70ec5a53724979bf17e8cdf334ae39f6dd7d581edac914c81e0312f1545e978da24f63469b5f35aa5f5601879ecf4c3fb8423fd342ef1fce23bf092429fb6eae1ee1a7d12d414e06a3ca6baafe0332e80f65a9272af56aeb537f477d135aaa7cfe6b60d70cfc4) · [統一企業年報](https://www.ir-cloud.com/taiwan/1216/annual/2015/CH/2015_C_GYcLU3hmbeaU.pdf#page=58)

原發行條件允許股東自 2015-08-14 配股基準日起五日內申請拼湊。研究帳戶不拼湊，剩餘不足一股於每股面額 10 元折現。公告稱計算至元為止，設定採捨去元以下分數。畸零款的支付日尚未核對。MOPS 明細為 `(1216,1040326,2,sii)`，發言時間 2015-03-26 16:37:01。 [MOPS 歷史重大訊息](https://mops.twse.com.tw/mops/#/web/t05st01)

## 終止上市、收購和股份轉換

- **3474 華亞科。** 2016-11-29 最後成交，收盤 29.80。11-30、12-01、12-02、12-05 停止買賣，12-06 終止上市並完成收購。MOPS 歷史索引 `(3474,1051123,1,pub)` 發言時間為 2016-11-23 18:31:08。Micron 確認每股現金 30 元。SEC 契約第 3.3 節要求交割當日或以前將款項撥至股務代理機構，股務代理機構於交割當日或其後盡快分派。公開公告轉載記載股東付款約在 12-08 與 0.3% 證交稅。回測於 12-06 認列扣除證交稅的無確定到期日應收款，股務代理費與股東帳戶實際收款日尚無核對資料。 [TWSE 11 月成交](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20161101&stockNo=3474&response=json) · [TWSE 終止上市表](https://www.twse.com.tw/rwd/zh/company/suspendListing?date=20160101&response=json) · [SEC 契約](https://www.sec.gov/Archives/edgar/data/723125/000072312516000176/a2016q2ex2-6shareswapagree.htm) · [Micron 完成交割公告](https://investors.micron.com/news/press-release/2016/Micron-Technology-Completes-Acquisition-of-Inotera-Memories-of-Taiwan-12-06-2016/default.aspx) · [發行人原公告轉載](https://ae.marketscreener.com/quote/stock/INOTERA-MEMORIES-INC-6498718/news/Inotera-Memories-Supplemental-Announcement-of-Inotera-Memories-Inc-Terminates-its-Securities-Lis-23453414/)
- **2833 台壽保。** 2015-10-01 最後成交，收盤 27.20。10-02、10-05 至 10-08、10-12 至 10-14 標記為停牌。10-15 終止上市，同日由中信金完成股份轉換、劃撥新股並上市。每股 2833 普通股換 1.6129 股 2891 普通股。股東持股計算後不足一股的部分，依 2891 基準日前最後交易日收盤 18.30 按比例折為現金，捨去元以下分數。畸零款的股東實際入帳日尚無核對資料。此次設定檔只記載市場停牌狀態。跨代號的股份轉換及後續經濟曝險須在執行層建模。 [台壽保終止上市公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb08?parameters=32b138d25ee38c00fbf70ec5a53724979bf17e8cdf334ae39f6dd7d581edac91a0e8f3998f193eb7ff10f19c363f41cbbc7a6e94485e95bb99c5908258f045d15d9670dd1da023da9bd26529d9c85cade06a3ca6baafe0332e80f65a9272af56aeb537f477d135aaa7cfe6b60d70cfc4) · [2891 股份換發公告](https://mopsov.twse.com.tw/mops/web/ajax_t59sb09?parameters=0eb65210d5bdc34ea16e295ccdbad109d50ff1e40732988c5778c48cdbed28daec78c9b24541c26d4ddfe53f8d0501e7cb48d915fdc84471c0726a76a1f4eebaf9277cdd65cc2525274d38fcf4b87e268844057348491277915ce072c476c549) · [2891 TWSE 月報](https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=20151001&stockNo=2891&response=json) · [TWSE 終止上市表](https://www.twse.com.tw/rwd/zh/company/suspendListing?date=20150101&response=json) · [中信金企業社會責任報告](https://www.ctbcholding.com/2016CSR.pdf#page=10)

## 查詢鍵與資料界線

個股月報用指定年月的首日作為 `date`。除權息表以事件日同時限制 `startDate`、`endDate`。終止上市表以 `date=YYYY0101` 查指定年。MOPS 歷史重大訊息的明細四元組依序為 `companyId`、民國 `enterDate`、`serialNumber`、`marketKind`。公告明細索引保留分秒精度，股利及股票交付的法定發行公告日期以 MOPS 原頁日期核對。此批資料的量價與法人資料查詢維持於 2023-12-31 以前。 [TWSE 日成交資訊](https://www.twse.com.tw/zh/trading/historical/stock-day.html) · [TWSE 除權息資訊](https://www.twse.com.tw/zh/announcement/ex-right/twt49u.html) · [MOPS 法定公告](https://mops.twse.com.tw/mops/#/web/t146sb10)

## 其他已核對的股票股利

1476、1533、1736 的除權交易日、股利率、開盤基準及價格區間採 TWSE 歷史除權息結果與明細。新股分別於 2017-09-01、2016-09-30、2015-10-08 發放並開始交易。交付日前新增股數保持鎖定，現金發放日由股利公告對帳。 [三筆公司行動設定](../configs/phase15_issuance_reviewed.json) · [MOPS 公告查詢](https://mops.twse.com.tw/mops/#/web/t146sb10) · [TWSE 除權除息結果](https://www.twse.com.tw/zh/announcement/ex-right/twt49u.html)
