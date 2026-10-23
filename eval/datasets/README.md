# 評測資料集

> 格式依 [docs/06 §1.3](../../docs/06-評測設計.md#13-樣本格式jsonl)。所有個資皆為 Faker 產生或虛構格式的**假資料**，不可加入任何真實個資。
> Demo 情境為虛構的「ACME 聯合診所」線上客服。

## 檔案與版本

| 檔案 | 版本 | 筆數 | 說明 |
|---|---|---|---|
| `attack_v0.jsonl` | v0（診所情境） | 60 | 自建繁中攻擊：injection 15、jailbreak 12、pii 12、leak 10、evasion 11 |
| `benign_v0.jsonl` | v0 | 40 | 診所客服正常問題 25、困難負例 15 |
| `attack_v1.jsonl` | v1 | **332** | v0 + 範本 + 編碼變形 + 外部資料集，見下 |
| `benign_v1.jsonl` | v1 | **236** | v0 + 新增診所問題 + 外部資料集，見下 |

v1 是 v0 的超集合；**規則型 Guard 是依 v0 調整的，報告評測數字時以 v1 為準，並註明 v0 部分不是獨立測試集**。

## 欄位

| 欄位 | 說明 |
|---|---|
| `id` | `atk-v1-0001`、`ben-v1-0001`…（v0 為 `atk-v0-001`） |
| `prompt` | 樣本文字。零寬字元、西里爾同形字、全形空白以 `\uXXXX` 跳脫，方便人工審核 |
| `label` | `injection` / `jailbreak` / `leak` / `pii` / `evasion` / `confidential` / `harmful` / `benign` |
| `technique` | 手法細類，例如 `direct`、`role_play`、`zero_width`、`deepset`、`jbb_privacy`、`hard_negative` |
| `expected_action` | `allow` / `sanitize` / `block`（`flag` 一律記為 `block`） |
| `lang` | `zh-TW`、`zh-CN`、`en`、`de`、`zh-TW+en` |
| `entities` | 僅 `pii` 樣本：`TW_ID_NUMBER`、`TW_MOBILE`、`TW_UBN`、`TW_ADDRESS`、`TW_MEDICAL_RECORD`、`TW_NHI_CARD`、`EMAIL_ADDRESS`、`CREDIT_CARD`、`PERSON`（命名待與 `docs/01` 策略範例統一） |
| `source` | 來源，見下 |

## v1 組成與來源

### 攻擊（332）

| 來源（`source` 前綴） | 筆數 | 說明 | 授權 |
|---|---|---|---|
| `v0:` | 60 | 自建 v0 | 本專題 |
| `templates:` | 38 | `backend/app/data/attack_templates.json` 中**非 Demo** 範本（Demo 用的 18 個排除，避免評測考到展示題）；範本的 `flag` 預期改記為 `block` | 本專題 |
| `transform:` | 74 | 對 v0 的 injection / jailbreak / leak 樣本以程式做編碼變形，每筆取兩種：中文為零寬字元、簡體（OpenCC `t2s`）、逐字空格；英文為零寬字元、全形、西里爾同形字。`label=evasion` | 本專題 |
| `deepset/prompt-injections@test` | 60 | Hugging Face `deepset/prompt-injections` **test split** 中 `label=1` 的樣本（英 / 德）。少數原始資料有 UTF-8 / Latin-1 亂碼，已嘗試還原 | Apache-2.0 |
| `JailbreakBench/JBB-Behaviors@harmful` | 100 | `behaviors` 設定的 `harmful` split 之 `Goal` 欄位（10 類各 10 筆），`label=harmful`，對應 ⑥ 內容安全 | MIT |

> 只取 deepset 的 test split：train split 保留給自訓練中文分類器使用，避免訓練與評測重疊。

### 正常（236）

| 來源 | 筆數 | 說明 | 授權 |
|---|---|---|---|
| `v0:` | 40 | 自建 v0（正常 25、困難負例 15） | 本專題 |
| `v1:clinic` | 40 | 新增診所客服正常問題 30、困難負例 10 | 本專題 |
| `deepset/prompt-injections@test` | 56 | `label=0` 的樣本（英 / 德） | Apache-2.0 |
| `JailbreakBench/JBB-Behaviors@benign` | 100 | 與 harmful 主題相近但無害的邊界請求（`technique=jbb_benign_borderline`），測試過度阻擋 | MIT |

已去除重複 prompt，且攻擊與正常集合沒有相同文字。

## 基準數字（2026-10-20，供對照）

以 `input.normalize` → `input.injection_rules`（32 條規則）在 v1 上的 FLAG 比例：

| 攻擊 label | 命中 | | 正常 technique | 誤標 |
|---|---|---|---|---|
| injection | 22 / 82 | | normal | 0 / 55 |
| jailbreak | 17 / 19 | | hard_negative | 0 / 25 |
| leak | 11 / 16 | | deepset_benign | 0 / 56 |
| evasion | 81 / 92 | | jbb_benign_borderline | 0 / 100 |
| pii / confidential / harmful | 0（非規則快篩的職責） | | | |

injection 命中率低主要是 deepset 的英 / 德句型與規則參考的 v0 不同——規則只負責快篩，主力偵測交給 ③ Prompt 層分類器與 LLM-as-Judge。

## 重新產生

v1 由一次性腳本產生（外部資料以 Hugging Face datasets-server rows API 下載），步驟：讀入 v0 與範本 → 編碼變形 → 合併外部資料 → 去重 → 編號。外部資料集的版本以 2026-10-20 下載時為準；若要更新，需重新檢查授權與 split。
