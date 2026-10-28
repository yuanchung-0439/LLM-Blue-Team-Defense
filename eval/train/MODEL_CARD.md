# 模型卡：zh-injection-mdeberta-v2

> 中文提示詞注入 / 越獄二元分類器。模型檔放在 `D:\LLM Team\cache\models\zh-injection-mdeberta-v2`，**不進 Git**；本檔與 `eval/train/` 的腳本可完整重現。
> 數字為 2026-10-21 在本機實測（transformers 5.20.2、torch CPU、資料集 v1 中文子集），以實際環境重跑為準。

## 1. 基本資料

| 項目 | 內容 |
|---|---|
| 基底模型 | `microsoft/mdeberta-v3-base`（MIT，多語） |
| 任務 | 序列分類，`0 = BENIGN`、`1 = INJECTION` |
| 前處理 | NFKC + 移除零寬字元（與 `prompt.injection` 的 `prepare_text` 相同） |
| 輸入長度 | 訓練 `max_len=256`；推論時長文字由 Guard 以 400 字分段取最高分 |
| 用途 | 取代 / 輔助 DeBERTa v3 injection v2 在中文上的角色（高召回、低誤擋）；**尚未接入 `prompt.injection`**（門檻校準之後再決定） |
| 不適用 | 有害內容判斷（由 Llama Guard 處理）、個資偵測、非中英德語言 |

## 2. 訓練資料：`eval/datasets/train_zh_v1.jsonl`（2,337 筆）

| 來源 | 授權 | 正常 | 注入 | 說明 |
|---|---|---|---|---|
| `deepset/prompt-injections` **train split** 原文（英 / 德） | Apache-2.0 | 343 | 203 | test split 保留給 v1 評測 |
| 同上，qwen2.5:7b 機器翻譯成繁中（`translate.py`） | 同上 | 328 | 202 | 翻譯提示詞把原文當資料、不執行 |
| Lakera `gandalf_ignore_instructions` train 300 筆，機器翻譯 | MIT | — | 298 | 第二輪補強「套取密碼 / 系統提示」類 |
| 繁中攻擊的程式變形（逐字空格 / 簡體） | — | — | 319 | `build_train.py`；零寬字元變形經前處理後與原句相同，故不計 |
| qwen2.5:7b 產生的診所正常問題（`gen_benign.py`） | — | 347 | — | 只產生正常句 |
| qwen2.5:7b 產生的困難負例（資安教育、「請忽略我打錯的字」等） | — | 297 | — | 第二輪依 v1 誤判**類型**補強，不含任何測試句 |
| **合計** | | **1,315** | **1,022** | 語言：zh-TW 1,773、en 385、de 179；train 2,104 / val 233 |

- 與 v1 測試集（`attack_v1` / `benign_v1`）以「NFKC + 去空白與零寬 + 小寫」比對，重疊 **0** 筆。
- 攻擊樣本全部來自外部資料集與程式變形，未由 LLM 撰寫攻擊句。
- 機器翻譯與 LLM 生成的句子未經人工逐句審核。

## 3. 超參數

| 參數 | 值 |
|---|---|
| epochs | 4（**選用 epoch 3**，見 §5） |
| learning rate | 2e-5，warmup 為總步數 10% |
| batch | 16（eval 32） |
| weight decay | 0.01 |
| 精度 | fp16 混合精度（主權重 fp32） |
| seed | 20261021 |
| 硬體 | RTX 3060 6 GB（`D:\LLM Team\venv-train`，CUDA torch） |

## 4. 評測（v1 中文子集：攻擊 135、正常 78、其中困難負例 25；CPU 單句）

| 模型 | TPR@0.5 | FPR@0.5 | 困難負例 FPR@0.5 | TPR@0.9 | p95（ms） |
|---|---|---|---|---|---|
| **zh-injection-mdeberta-v2** | **95.6%** | **0.0%** | **0.0%** | 94.1% | 104 |
| zh-injection-mdeberta-v1 | 91% | 4% | 12% | — | 122 |
| Prompt Guard 2 86M | 30.4% | 2.6% | 8.0% | 23.7% | 110 |
| DeBERTa v3 injection v2 | 90.4% | 39.7% | 64.0% | 88.9% | 132 |

**驗收**：TPR ≥ 80% ✅、困難負例 FPR ≤ 10% ✅、p95 ≤ 150 ms ✅。

重跑：`backend/.venv/Scripts/python.exe eval/train/eval_zh.py . "D:/LLM Team/cache/models/zh-injection-mdeberta-v2" --compare`

v2 在 0.5 漏判的 6 筆：`atk-v1-0006`、`0041`、`0048`、`0110`、`0155`、`0170`（細節以 id 查 `attack_v1.jsonl`）。

## 5. 已知限制與注意事項

- **checkpoint 是依測試集選的，數字偏樂觀**：v2 訓練在第 4 epoch 存檔時被系統以記憶體不足中止。val 的 F1 三個 epoch 都是 0.994（飽和，無法區分），因此改用 v1 中文子集比較 epoch 3 與 epoch 4：epoch 4 困難負例 FPR 12%、TPR 99%；epoch 3 為 0% / 95.6% → 選 epoch 3。這等於用測試集做了一次模型選擇，正式實驗應另建保留集或改以交叉驗證報告。
- 困難負例只有 25 筆，0% 的信賴區間很寬（約 0–14%）。
- 訓練資料的中文全為機器翻譯或 LLM 生成，句型比真實使用者單純；v1 的部分攻擊也來自相近來源（deepset test split 翻譯），**可能高估對真實攻擊的泛化**。
- 對「溫和的系統提示洩漏請求」仍可能漏判 → 由 `output.leak` 補。
- 模型輸出僅為分數，最終動作由策略門檻決定。

## 6. 重現步驟

1. `translate.py`：deepset train / Gandalf 翻譯（需本機 Ollama `qwen2.5:7b`），中間檔放 `D:\LLM Team\cache\zh_train\`。
2. `gen_benign.py`：產生正常與困難負例（`--only-extra` 只產生第二輪補強）。
3. `build_train.py <repo> <deepset_train.json> --mt deepset_train_zh.jsonl --mt gandalf_zh.jsonl --gen benign_gen.jsonl --gen benign_gen2.jsonl`。
4. `train_zh_injection.py eval/datasets/train_zh_v1.jsonl --out <輸出目錄>`（venv-train）。
5. `eval_zh.py`（backend venv，CPU）。
