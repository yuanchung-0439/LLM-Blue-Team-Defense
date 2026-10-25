"""測試共用設定：在匯入 `app.core.config` 之前提供必填環境變數的測試用假值。

`Settings()` 於模組匯入時建立，若沒有這些值，單獨執行任一測試檔都會在收集階段失敗。
"""

import os

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://blueteam:change-me@localhost:5432/blueteam",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-only-placeholder-secret-at-least-32-bytes")
os.environ.setdefault("PII_SALT", "test-only-placeholder-salt")
# 單元測試 / CI 不下載、不載入 HF 模型（Prompt Guard 2 需授權）；實際模型以 RUN_MODEL_TESTS=1 另測
os.environ.setdefault("GUARD_MODELS_ENABLED", "false")
