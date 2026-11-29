from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """由環境變數或本機 `.env` 載入的應用程式設定。"""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str
    redis_url: str
    alert_min_severity: Literal["low", "medium", "high", "critical"] = "high"
    """Webhook 的最低事件嚴重度；BLOCK 一律符合條件。"""
    alert_webhook_url: str = ""
    """告警 webhook 位址，支援 Discord；留空停用。"""
    alert_public_base_url: str = "http://localhost:5173"
    """組成 webhook 事件連結的前端基底網址。"""
    jwt_secret: str = Field(min_length=32)
    jwt_expire_minutes: int = 60
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    ollama_base_url: str = "http://localhost:11434"
    default_model: str = "ollama/breeze2:8b"
    embedding_model: str = "ollama/bge-m3"
    fallback_model: str = "ollama/qwen3:4b-instruct"
    """主模型重試仍失敗時改呼叫一次的備援模型；空字串表示不啟用。"""
    tool_model: str = "ollama_chat/qwen3:4b-instruct"
    """`ollama/` 不套用對話模板，實測連「你好」都會呼叫工具；工具規劃一律走 `ollama_chat/`。"""
    judge_model: str = "ollama/qwen3:4b-instruct"
    chat_temperature: float = 0.3
    max_output_tokens: int = 1024
    """主模型回應的 token 上限；用戶端指定較小值時沿用用戶端的值。
    實測 breeze2:8b 被要求背誦系統提示時會不斷重複，沒有上限時單筆請求卡住 9 分鐘。"""
    """呼叫端未指定 temperature 時的預設值；breeze2:8b 在預設 0.8 時較常複誦分隔標記。"""
    guard_device: str = "cpu"
    guard_models_enabled: bool = True
    """false 時需要 HF 模型的 Guard 不載入模型並放行（僅供單元測試 / CI；正式環境不可關閉）。"""
    risk_tracking_enabled: bool = True
    """Session 風險累積；測試設為 false，避免整合測試的大量阻擋把 seed 帳號升級為 strict。"""
    zh_injection_model: str = ""
    """自訓練中文注入分類器的本機目錄（模型不進 Git）；空字串或路徑不存在時退回 DeBERTa。"""
    pii_salt: str = Field(min_length=16)
    demo_mode: bool = False

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_cors_origins(cls, value: object) -> object:
        """支援 `.env.example` 使用的逗號分隔來源清單。"""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


settings = Settings()
