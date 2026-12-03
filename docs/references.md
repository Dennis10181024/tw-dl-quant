# 研究文獻與程式對應

查核日期為 2026-12-03（台北時間）。文獻查核依可取得的出版頁、作者機構或官方論文。表內標示為後續的項目屬研究設計，須先通過資料、引擎與樣本驗收。

## 標籤、驗證與交易方法

| 文獻 | 採用處及適用範圍 | 可引用的方法與必須自行估計的設定 |
| --- | --- | --- |
| López de Prado（2018），*Advances in Financial Machine Learning*。 [Wiley 書目與章節](https://uat.store.wiley.com/en-sg/advances-in-financial-machine-learning-p-9781119482109) | 第 3 章的 Triple-Barrier、Meta-Labeling 與第 7 章的金融資料交叉驗證。本專題對應 `src/twquant/labeling.py`，障礙、時間出場與成交依 `src/twquant/engine.py`。 | 上、下及垂直障礙定義事件，訓練樣本與驗證事件重疊需清除。持有期限、障礙寬度、保守日 K 順序、成本與隔離長度皆依此專題資料和設計決定。 |
| Joubert（2022），*Meta-Labeling: Theory and Framework*。 [SSRN 工作論文](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4032018) | 以原始策略給定方向後，評估第二階段篩選。核到書目與摘要。對應 `src/twquant/labeling.py`，機率模型待後續。 | 本專題使用完整淨損益判讀正標籤。論文的受控比較支持研究設計，未提供台股最適分類門檻。 |
| Kaminski 與 Lo（2014），*When Do Stop-Loss Rules Stop Losses?*。 [正式版 DOI](https://doi.org/10.1016/j.finmar.2013.07.001) · [MIT 作者稿](https://dspace.mit.edu/entities/publication/bb69ca4b-0cdc-487f-831d-63b2e84fafee) | 停損效益依動態及報酬過程而異。文獻研究以累積損失調降曝險，`src/twquant/engine.py` 的每筆 OHLC 停損是本專題的操作化。 | 比較同成本、同訊號、同資產範圍下的出場規則。ATR 倍數、分批比例、拖尾與時間上限按訓練期實證決定。 |
| Barber、Lee、Liu 與 Odean（2009），*Just How Much Do Individual Investors Lose by Trading?*。 [RFS 正式版](https://doi.org/10.1093/rfs/hhn046) · [作者所存全文](https://faculty.haas.berkeley.edu/odean/Papers%20current%20versions/JustHowMuchDoIndividualInvestorsLose_RFS_2009.pdf) | 使用台灣 1995–1999 交易史研究投資人群體。交易成本、個人與法人行為可作研究背景，對應 `src/twquant/engine.py` 與績效統計。 | 市場與時期限制顯著。法人一天淨買超的門檻、研究期間費率及滑價須由本專題資料或官方規則決定。 |
| Bailey、Borwein、López de Prado 與 Zhu（2017），*The Probability of Backtest Overfitting*。 [正式版 DOI](https://doi.org/10.21314/jcf.2016.322) · [加州大學研究機構存本](https://escholarship.org/uc/item/4w1110bb) | 管理多次挑選參數導致的回測過擬合。對應 `src/twquant/labeling.py` 的時間切割流程與後續試驗紀錄。 | 收集所有候選試驗結果，保留樣本外區段。原論文的 PBO／CSCV 待有合格績效資料再評估，與本專題的 chronological walk-forward 各有用途。 |
| Wilder（1978），*New Concepts in Technical Trading Systems*。 [原書書目](https://books.google.com/books?vid=ISBN0894590278) | ATR 與 RSI 的方法來源，對應 `src/twquant/strategy.py`。 | True Range 將相對前收的跳空納入。EMA20／EMA60、ATR 週期、平滑實作及停損倍數需要明訂，價格尺度由本專題事件及原價資料決定。 |

## 後續模型與評價

| 文獻 | 採用處及適用範圍 | 待自行校準 |
| --- | --- | --- |
| Fischer 與 Krauß（2018），*Deep learning with long short-term memory networks for financial market predictions*。 [EJOR DOI](https://doi.org/10.1016/j.ejor.2017.11.054) · [作者機構書目](https://cris.fau.de/publications/208534319/?lang=en_GB) | 美股大型股的 LSTM 分類案例，提供對照模型的動機。對應後續模型實驗，本輪無 LSTM 程式。 | 使用本專題樣本與相同交易引擎，重新決定序列特徵、標籤與成本。 |
| Bai、Kolter 與 Koltun（2018），*An Empirical Evaluation of Generic Convolutional and Recurrent Networks for Sequence Modeling*。 [作者預印本](https://arxiv.org/abs/1803.01271) · [模型原始碼](https://github.com/locuslab/TCN/blob/master/TCN/tcn.py) | 因果卷積、dilation、residual TCN 作主要深度學習候選，輸入由 `src/twquant/labeling.py` 提供。論文主要是一般序列任務。 | 20 日窗是課題規格，感受野、層數、kernel、通道及 dropout 需按開發資料驗證，先確保特徵在訊號時已可得。 |
| Grinsztajn、Oyallon 與 Varoquaux（2022），*Why do tree-based models still outperform deep learning on typical tabular data?*。 [NeurIPS 正式論文](https://papers.neurips.cc/paper_files/paper/2022/hash/0378c7692da36807bdec87ab043cdadc-Abstract-Datasets_and_Benchmarks.html) | 典型表格資料的樹模型對照支持強基準需求。對應後續 LightGBM，與 Logistic Regression 及序列模型採共同樣本切割。 | 開發期統一試驗預算、資料範圍與曝險比較，重新挑選特徵及有效複雜度。 |
| Ke 等（2017），*LightGBM: A Highly Efficient Gradient Boosting Decision Tree*。 [NeurIPS 正式論文](https://papers.neurips.cc/paper/2017/hash/6449f44a102fde848669bdd9eb6b76fa-Abstract.html) | 提供梯度提升決策樹的實作依據，對應後續階段的分類基準。 | 最小葉節點樣本、學習率、樹深、試驗數與機率校準取自開發資料。 |
| Guo、Pleiss、Sun 與 Weinberger（2017），*On Calibration of Modern Neural Networks*。 [ICML 正式論文](https://proceedings.mlr.press/v70/guo17a.html) | 以獨立驗證集做 temperature scaling，配合可靠度、Brier Score 與排序／分類指標評估。對應後續模型校準，切割與特徵出口位於 `src/twquant/labeling.py`。原論文的基準涵蓋影像與文字分類。 | 溫度及決策門檻需要獨立的開發驗證資料。交易門檻另依成本、交易機會、淨期望值及資本曝險決定。 |
| Wu、Cheng、Luo、Yen 與 Wu（2026），*A study on signal filtering techniques in trend-following strategies with LSTM integration*。 [正式版 DOI](https://doi.org/10.1016/j.eswa.2025.128785) · [北科大出版紀錄與摘要](https://ntut.elsevierpure.com/zh/publications/a-study-on-signal-filtering-techniques-in-trend-following-strateg/) | 期刊正式卷期為 2026，DOI 的年份為 2025。摘要可確認研究用四種股價指數期貨驗證入場過濾。可參考規則先產生候選、模型再篩選的實驗。此處未核讀全文實驗設定。 | 台股單股的法人門檻、交易成本、成交限制、曝險或勝率均需本專題重新驗證。模型候選輸入對應 `src/twquant/labeling.py`。 |

## 分析原則

期末報告應在相同交易引擎、成本與訊號母體下，呈現多個開發時間切片的完整部位淨勝率、淨期望值、最大回撤與樣本數。模型分類表現另列 Brier Score、PR-AUC、Precision 和 Recall，並用相同交易數或相近曝險的隨機過濾作為控制。先鎖定最終模型版本、機率門檻及策略設定，才考慮執行保留區段的一次樣本外測試。
