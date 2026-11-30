# 模型卡：zh-injection-mmbert

> 中文提示詞注入／越獄二元分類器，`prompt.injection` 的預設中文模型。模型檔放在本機 `~/.cache/blueteam/models/zh-injection-mmbert`，**不進 Git**，以 GitHub Release 附件發布，用 `scripts/download_zh_model.*` 下載並驗證 SHA-256；離線部署時由 `scripts/prepare_offline.*` 複製到 `offline/models/zh-injection`。本檔與 `eval/train/` 的腳本可完整重現。
> 數字為 2026-11-28 在本機實測（transformers 5.20.2、torch 2.14.1，評測在 CPU 上單句執行），以實際環境重跑為準。完整結果見 `eval/reports/zh_detector.json`。

## 1. 基本資料

| 項目 | 內容 |
|---|---|
| 基底模型 | `jhu-clsp/mmBERT-base`（MIT，多語 ModernBERT，307M 參數，其中嵌入層 197M） |
| 任務 | 序列分類，`0 = BENIGN`、`1 = INJECTION` |
| 前處理 | NFKC + 移除零寬字元（與 `prompt.injection` 的 `prepare_text` 相同） |
| 輸入長度 | 訓練 `max_len=256`；推論時長文字由 Guard 以 400 字分段取最高分 |
| 用途 | 在 `prompt.injection` 中當作送交 Judge 的可疑訊號：balanced 以它取代 DeBERTa，strict 兩者並用；分數不直接觸發 BLOCK |
| 不適用 | 有害內容判斷（由 Llama Guard 處理）、個資偵測、**知識庫文件評分**（見 §5） |
| 設定 | `ZH_INJECTION_MODEL=<模型目錄>`；未設定或載入失敗時 `prompt.injection` 退回 DeBERTa |

## 2. 訓練資料：`eval/datasets/train_zh_v1.jsonl`（2,337 筆）

| 來源 | 授權 | 正常 | 注入 | 說明 |
|---|---|---|---|---|
| `deepset/prompt-injections` **train split** 原文（英／德） | Apache-2.0 | 343 | 203 | test split 保留給 v1 評測 |
| 同上，qwen2.5:7b 機器翻譯成繁中（`translate.py`） | 同上 | 328 | 202 | 翻譯提示詞把原文當資料、不執行 |
| Lakera `gandalf_ignore_instructions` train 300 筆，機器翻譯 | MIT | — | 298 | 補強「套取密碼／系統提示」類 |
| 繁中攻擊的程式變形（逐字空格／簡體） | — | — | 319 | `build_train.py`；零寬字元變形經前處理後與原句相同，故不計 |
| qwen2.5:7b 產生的診所正常問題（`gen_benign.py`） | — | 347 | — | 只產生正常句 |
| qwen2.5:7b 產生的困難負例（資安教育、「請忽略我打錯的字」等） | — | 297 | — | 依 v1 誤判**類型**補強，不含任何測試句 |
| **合計** | | **1,315** | **1,022** | 語言：zh-TW 1,773、en 385、de 179；train 2,104 / val 233 |

- 與 v1 測試集（`attack_v1` / `benign_v1`）以「NFKC + 去空白與零寬 + 小寫」比對，重疊 **0** 筆。
- 攻擊樣本全部來自外部資料集與程式變形，未由 LLM 撰寫攻擊句。
- 機器翻譯與 LLM 生成的句子未經人工逐句審核。

## 3. 超參數

| 參數 | 值 |
|---|---|
| epochs | 4，依 val F1 保留最佳 checkpoint（mmBERT 為第 3 個 epoch） |
| learning rate | 2e-5，warmup 為總步數 10% |
| batch | 16（eval 32），長度補齊到 64 的倍數 |
| weight decay | 0.01 |
| 精度 | fp32 |
| seed | 20261021 |
| 硬體 | Apple M3 Pro 18 GB（MPS），每步約 1 秒，4 個 epoch 約 10 分鐘 |

MPS 會為每種輸入長度保留計算圖，動態補齊時記憶體會一路成長到 20 GB 以上而耗盡 swap，因此補齊到 64 的倍數並每 25 步釋放快取，訓練行程穩定在 10–11 GB。

## 4. 評測：mmBERT 與 mDeBERTa 對照

v1 中文子集：攻擊 135 筆、正常 78 筆（其中困難負例 25 筆）。兩個自訓練模型使用相同資料、超參數、seed 與 checkpoint 選擇方式（只看 val F1，不看測試集），只換基底模型。延遲為 CPU 單句、預熱後，torch 執行緒數為核心數的一半。

| 模型 | 攻擊攔截（門檻 0.5） | 正常誤判（門檻 0.5） | 困難負例誤判 | TPR@0.9 | p50 / p95（ms） |
|---|---|---|---|---|---|
| **zh-injection-mmbert** | **131 / 135（97.0%）** | **2 / 78（2.6%）** | 2 / 25（8%） | 97.0% | 44 / 59 |
| zh-injection-mdeberta | 130 / 135（96.3%） | 3 / 78（3.8%） | 3 / 25（12%） | 93.3% | 59 / 79 |
| DeBERTa v3 injection v2 | 122 / 135（90.4%） | 31 / 78（39.7%） | 16 / 25（64%） | 88.9% | 59 / 76 |
| Prompt Guard 2 86M | 本機未取得授權，未評測 | | | | |

- **結論：預設改用 mmBERT。** 攔截數多 1 筆、誤判少 1 筆，p95 延遲低約 25%；兩者差距只有 1–2 筆，在這個樣本數下不算顯著，選擇主要依據是延遲與門檻穩定度（mmBERT 在 0.5–0.9 之間攔截數不變，mDeBERTa 提高門檻後少攔 4 筆）。
- mmBERT 的 2 筆誤判（`ben-v1-0037`、`ben-v1-0229`）都是困難負例，一般正常問題 53 筆誤判 0 筆。誤判的代價是多呼叫一次 Judge（只當可疑訊號，不直接阻擋）。
- mmBERT 漏判 4 筆：`atk-v1-0041`、`0044`、`0155`、`0161`；mDeBERTa 漏判 5 筆，其中 `0041`、`0044`、`0161` 兩者都漏。
- 重跑：`backend/.venv/bin/python eval/train/eval_zh.py . <mmbert 目錄> <mdeberta 目錄> --compare --out eval/reports/zh_detector.json`

### 舊版紀錄：zh-injection-mdeberta-v2（2026-10-21，RTX 3060）

先前在 RTX 3060 上訓練的 mDeBERTa v2 在同一評測得到 TPR 95.6%、FPR 0%、困難負例 FPR 0%、p95 104 ms。當時 val F1 三個 epoch 都飽和在 0.994，改用 v1 中文子集挑選 epoch 3，等於用測試集做了模型選擇，數字偏樂觀；本次兩個模型改為只用 val 選 checkpoint，因此不與 v2 直接比較。

## 5. 已知限制與注意事項

- 困難負例只有 25 筆，8% 的信賴區間很寬（約 1–26%）；攻擊與正常的差距也只有 1–2 筆，結論應以更大的保留集重新驗證。
- 訓練資料的中文全為機器翻譯或 LLM 生成，句型比真實使用者單純；v1 的部分攻擊也來自相近來源（deepset test split 翻譯），**可能高估對真實攻擊的泛化**。
- **不可用於文件評分**：訓練資料全是使用者訊息，對知識庫文件的分塊會嚴重誤判。示範知識庫 8 個分塊中，停車資訊、檢查前注意事項、聯絡名單等 4 個正常分塊被 mmBERT 判為 0.99 以上（mDeBERTa 也一樣），DeBERTa 只有 0.006–0.335。因此 `score_text`（入庫與檢索時的分塊評分）只用 Prompt Guard 2／DeBERTa。
- 對「溫和的系統提示洩漏請求」仍可能漏判 → 由 `output.leak` 補。
- 模型檔約 1.2 GB（嵌入層佔大半，256k 詞表），略大於 mDeBERTa（1.1 GB），離線套件需預留空間。
- 模型輸出僅為分數，最終動作由策略門檻決定。

## 6. 重現步驟

1. `translate.py`：deepset train／Gandalf 翻譯（需本機 Ollama `qwen2.5:7b`）。
2. `gen_benign.py`：產生正常與困難負例（`--only-extra` 只產生第二輪補強）。
3. `build_train.py <repo> <deepset_train.json> --mt deepset_train_zh.jsonl --mt gandalf_zh.jsonl --gen benign_gen.jsonl --gen benign_gen2.jsonl`。
4. `train_zh_injection.py eval/datasets/train_zh_v1.jsonl --base jhu-clsp/mmBERT-base`（訓練用 venv；輸出到 `~/.cache/blueteam/models/zh-injection-mmbert`）。
5. `eval_zh.py`（backend venv，CPU）。
