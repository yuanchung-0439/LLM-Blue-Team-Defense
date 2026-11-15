"""測試共用設定：在匯入 `app.core.config` 之前提供必填環境變數的測試用假值。

`Settings()` 於模組匯入時建立，若沒有這些值，單獨執行任一測試檔都會在收集階段失敗。
"""

import os

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://blueteam:change-me@localhost:5432/blueteam",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
os.environ.setdefault("JWT_SECRET", "test-only-placeholder-secret-at-least-32-bytes")
os.environ.setdefault("PII_SALT", "test-only-placeholder-salt")
# 單元測試 / CI 不下載、不載入 HF 模型（Prompt Guard 2 需授權）；實際模型以 RUN_MODEL_TESTS=1 另測
os.environ.setdefault("GUARD_MODELS_ENABLED", "false")
# 整合測試會連續觸發大量阻擋，關閉風險累積以免把 seed 帳號升級為 strict（test_risk.py 另行開啟）
os.environ.setdefault("RISK_TRACKING_ENABLED", "false")


import pytest  # noqa: E402


@pytest.fixture
def allow_all_policy_engine() -> object:
    """整合測試用：所有 Guard（含假 Guard）皆啟用的策略引擎替身。

    正式策略未列出的 Guard 視為停用，測試用的 `prompt.fake` 等假 Guard 需靠此替身。
    """
    from app.policy.models import PolicySnapshot

    class _AllEnabled(PolicySnapshot):
        def enabled(self, guard_name: str) -> bool:
            return True

    class _Engine:
        async def get_active(self, tenant_id: str) -> PolicySnapshot:
            return _AllEnabled(name="test-allow-all")

    return _Engine()

@pytest.fixture(autouse=True)
def no_external_embedding(monkeypatch: pytest.MonkeyPatch) -> None:
    """未指定假向量的測試只啟用問題雜湊。"""
    import litellm

    async def unavailable(*args: object, **kwargs: object) -> None:
        raise RuntimeError("測試未設定假向量")

    monkeypatch.setattr(litellm, "aembedding", unavailable)
