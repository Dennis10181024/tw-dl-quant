# Online TCN 增量學習

這是台股深度學習期末專題的延伸研究。程式來自組員發布的快照 `787ff15a78b15c5b5dc3`，比較 E0 固定模型、E1 等權增量、E2 半衰期 60 個交易日，以及 E3 半衰期 250 個交易日。研究使用 44 檔台股與 60 日排名目標，在 2019–2023 年開發期回放。

| 檔案 | 用途 |
| --- | --- |
| `scripts/run_online_ranker.py` | 本機訓練與評估入口 |
| `src/online_ranker/` | 時間切割、增量訓練、權重及指標 |
| `experiment_config.json` | 發布版研究設定 |
| `notebooks/train_online_ranker_colab.ipynb` | Colab 執行流程，Drive 預設路徑可自行設定 |
| `source_manifest.json` | 快照 ID 與原始程式檔 SHA-256 |

## 執行

在此目錄使用 Python 3.12，安裝原專題的 `requirements-phase3.txt`，並依 CPU 或 CUDA 環境安裝 PyTorch。

```powershell
python -m pip install -r ../../requirements-phase3.txt matplotlib
python scripts/run_online_ranker.py --smoke --device cpu --out ../../artifacts/online_tcn/public-smoke
```

上面的 smoke test 使用合成資料，適合確認環境與程式能執行。正式實驗需要同一快照的研究輸入資料，取得後將 `--bundle` 指向解壓目錄中的 `dataset`，並指定 `--config experiment_config.json`。Colab Notebook 亦可用於正式訓練。

[期末簡報與結果總覽](https://github.com/Dennis10181024/tw-dl-quant/releases/tag/course-final-2026)
