# LLM Blue Team Defense — LLM 藍隊防禦閘道

> 一個架在「使用者 / 應用程式」與「大型語言模型」之間的**多層防禦閘道（AI Guardrail Gateway）**，
> 對每一次請求做輸入檢查、資料外洩防護（DLP）、提示詞防護、檢索防護、工具防護、輸出審查與執行期監控，
> 並提供**攻防演練台、即時監控儀表板與量化評測報告**。

| 項目 | 選定技術 |
|---|---|
| 前端 | React + TypeScript + Vite（前後分離 SPA） |
| 後端 API | FastAPI（Python 3.11+），Pydantic v2，SQLAlchemy 2.0 async |
| 資料庫 | PostgreSQL 16 + pgvector（RAG 向量檢索） |
| 快取 / 限流 | Redis（限流、熱門規則快取、背景任務佇列） |
| 模型接入 | LiteLLM（統一介面）→ Ollama 本地模型 / 雲端 API |
| 防禦核心套件 | Microsoft Presidio、pyahocorasick、LLM Guard、Prompt Guard / Llama Guard |
| 評測 | 自建攻擊資料集 + garak / promptfoo + 自動化評分 |
| 部署 | Docker Compose |

## 文件導覽

| 文件 | 內容 | 主要負責 |
|---|---|---|
| [00 專題總覽](docs/00-專題總覽.md) | 動機、要解決的實務問題、使用情境、範圍與成果呈現 | 全員 |
| [01 系統架構](docs/01-系統架構.md) | 整體架構圖、請求流程、Pipeline 設計、專案目錄結構 | 全員 |
| [02 防禦層技術規格](docs/02-防禦層技術規格.md) | 每一層、每一項防禦技術的作法、套件、優先級 | 資安攻防 |
| [03 後端 API 設計](docs/03-後端API設計.md) | FastAPI 模組、端點、請求/回應格式 | 網站 / 資安 |
| [04 資料庫設計](docs/04-資料庫設計.md) | PostgreSQL schema、ER 圖、索引、保存政策 | 網站 |
| [05 前端設計](docs/05-前端設計.md) | 頁面規劃、元件、展示流程 | 網站 |
| [06 評測設計](docs/06-評測設計.md) | 攻擊資料集、指標、消融實驗、報告格式 | 模型評測 |
| [08 部署與開發規範](docs/08-部署與開發規範.md) | Docker Compose、環境變數、Git 流程、測試 | 網站 |
| [10 前端操作與展示規劃](docs/10-前端操作與展示規劃.md) | 逐頁操作規格、互動元件、Demo 模式、15 分鐘 Demo 劇本、備案 | 網站 / 全員 |
| [12 技術總覽與處理事項](docs/12-技術總覽與處理事項.md) | 各部分使用的技術、必須處理的設定 / 陷阱 / 安全 / 測試事項、授權與版本鎖定、總檢查表 | 全員 |

## 技術參考

- OWASP Top 10 for LLM Applications 2025（各防禦層對應見 [02](docs/02-防禦層技術規格.md#附錄aowasp-llm-top-10-對應)）。
# LLM-Blue-Team-Defense
