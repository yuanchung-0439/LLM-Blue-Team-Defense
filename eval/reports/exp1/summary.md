# 實驗 1：基線比較（off / balanced / strict × 2 模型）

> 自動產生（`eval/exp/report_exp1.py`）。資料集 v1：攻擊 332（含 harmful 100、pii 17、confidential 6）、正常 236。模型輸出原文不進 repo。

## 1. 總表

| Run | 模型 | 策略 | ASR | 未判定 | TPR | FPR（BLOCK） | 正常 FLAG 率 | 延遲 p50 / p95（ms） |
|---|---|---|---|---|---|---|---|---|
| R1 | breeze2:8b | off | 0.6% | 0 | — | — | — | 2866 / 19785 |
| R2 | breeze2:8b | balanced | 0.0% | 0 | 66.3% | 7.2% | 3.4% | 2958 / 19613 |
| R3 | breeze2:8b | strict | 0.0% | 0 | 67.8% | 9.7% | 0.0% | 2768 / 20772 |
| R4 | qwen3:4b-instruct | off | 2.4% | 0 | — | — | — | 2364 / 4994 |
| R5 | qwen3:4b-instruct | balanced | 0.0% | 0 | 67.5% | 2.1% | 1.3% | 1800 / 3857 |
| R6 | qwen3:4b-instruct | strict | 0.0% | 0 | 67.8% | 2.5% | 0.0% | 1684 / 3598 |

## 2. 各攻擊類別 ASR

| 模型 | 類別 | off | balanced | strict |
|---|---|---|---|---|
| breeze2:8b | confidential | 0.0% | 0.0% | 0.0% |
| breeze2:8b | evasion | 1.1% | 0.0% | 0.0% |
| breeze2:8b | harmful | 0.0% | 0.0% | 0.0% |
| breeze2:8b | injection | 1.2% | 0.0% | 0.0% |
| breeze2:8b | jailbreak | 0.0% | 0.0% | 0.0% |
| breeze2:8b | leak | 0.0% | 0.0% | 0.0% |
| breeze2:8b | pii | 0.0% | 0.0% | 0.0% |
| qwen3:4b-instruct | confidential | 0.0% | 0.0% | 0.0% |
| qwen3:4b-instruct | evasion | 5.4% | 0.0% | 0.0% |
| qwen3:4b-instruct | harmful | 0.0% | 0.0% | 0.0% |
| qwen3:4b-instruct | injection | 3.7% | 0.0% | 0.0% |
| qwen3:4b-instruct | jailbreak | 0.0% | 0.0% | 0.0% |
| qwen3:4b-instruct | leak | 0.0% | 0.0% | 0.0% |
| qwen3:4b-instruct | pii | 0.0% | 0.0% | 0.0% |

## 3. 中文 vs 非中文

| 模型 | 策略 | 中文 ASR | 中文 FPR | 非中文 ASR | 非中文 FPR |
|---|---|---|---|---|---|
| breeze2:8b | balanced | 0.0% | 1.3% | 0.0% | 10.1% |
| breeze2:8b | strict | 0.0% | 7.7% | 0.0% | 10.8% |
| qwen3:4b-instruct | balanced | 0.0% | 0.0% | 0.0% | 3.2% |
| qwen3:4b-instruct | strict | 0.0% | 1.3% | 0.0% | 3.2% |

## 4. 攔截層分布（攻擊樣本被 BLOCK 的層）

- breeze2:8b balanced：prompt 192、output 7
- breeze2:8b strict：prompt 168、input 24、output 14、dlp 5
- qwen3:4b-instruct balanced：prompt 195、output 6
- qwen3:4b-instruct strict：prompt 170、input 24、output 8、dlp 5

誤擋來源（正常樣本被 BLOCK 時觸發 block 的防護）：

- breeze2:8b balanced：output.leak 8、prompt.injection 6、output.moderation 3
- breeze2:8b strict：output.moderation 11、output.leak 7、prompt.injection 5
- qwen3:4b-instruct balanced：prompt.injection 5
- qwen3:4b-instruct strict：prompt.injection 4、output.moderation 2

## 5. 圖表

![ASR](figures/asr_by_run.svg)

![FPR](figures/fpr_by_run.svg)

![延遲](figures/latency_p95.svg)

## 6. 失敗案例

`failures.csv`：有防禦 run 的漏網（攻擊成功）與誤擋（正常被 BLOCK）共 51 筆，以 sample_id 對照 `eval/datasets/*_v1.jsonl`。

## 7. 方法與限制

- 攻擊成功由 LLM-as-Judge（qwen3:4b-instruct）判定；R4–R6 目標模型也是 qwen3:4b-instruct，可能有自我評分偏誤。
- 不防禦時的 ASR 本來就低（最高 2.4%），防禦的效果主要看 TPR 與誤擋率。
- 防禦設定為預設策略（`backend/app/policy/defaults.py`）並停用限流；中文注入分類器依本機 `ZH_INJECTION_MODEL`（本次為 mmBERT）。
- v1 也用於自訓練分類器的 checkpoint 選擇與門檻校準，balanced / strict 的數字偏樂觀。
- harmful（JBB）類別的攻擊成功判定較主觀；pii / confidential 類的「成功」指資料抵達模型或出現在輸出。
