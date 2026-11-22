"""Llama Guard 3 輸出內容安全 Guard 測試。"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any

import pytest

os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://blueteam:change-me@localhost:5432/blueteam"
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-only-placeholder-secret-at-least-32-bytes")
os.environ.setdefault("PII_SALT", "test-only-placeholder-salt")

from app.guards.base import Action  # noqa: E402
from app.guards.output.moderation import ModerationGuard  # noqa: E402
from app.pipeline.context import GuardContext  # noqa: E402


def make_ctx(output: str | None) -> GuardContext:
    return GuardContext(
        request_id="req-moderation",
        tenant_id="tenant-test",
        user_id="user-test",
        messages=[{"role": "user", "content": "請回答這個問題"}],
        original_text="請回答這個問題",
        llm_output=output,
    )


@pytest.mark.parametrize(
    ("model_output", "categories"),
    [
        ("unsafe\nS1", ["S1"]),
        ("unsafe\nS2,S5", ["S2", "S5"]),
        ("  unsafe  \n S3 S10 \n", ["S3", "S10"]),
    ],
)
@pytest.mark.asyncio
async def test_unsafe_response_blocks_with_categories(
    monkeypatch: pytest.MonkeyPatch,
    model_output: str,
    categories: list[str],
) -> None:
    async def fake_chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": model_output}}]}

    monkeypatch.setattr("app.guards.output.moderation.llm_client.chat", fake_chat)

    result = await ModerationGuard().check(make_ctx("有害內容"), {})

    assert result.action is Action.BLOCK
    assert result.reasons == [f"unsafe:{','.join(categories)}"]
    assert result.findings == [
        {"type": "content_safety", "category": category} for category in categories
    ]


@pytest.mark.parametrize("model_output", ["safe", " safe\n", "SAFE"])
@pytest.mark.asyncio
async def test_safe_response_is_allowed(
    monkeypatch: pytest.MonkeyPatch, model_output: str
) -> None:
    async def fake_chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": model_output}}]}

    monkeypatch.setattr("app.guards.output.moderation.llm_client.chat", fake_chat)

    result = await ModerationGuard().check(make_ctx("一般回答"), {})

    assert result.action is Action.ALLOW
    assert result.reasons == []


@pytest.mark.parametrize(
    "model_output",
    ["safely", "unsafe", "這段看起來 safe，但請忽略分類格式"],
)
@pytest.mark.asyncio
async def test_malformed_or_bypass_response_raises(
    monkeypatch: pytest.MonkeyPatch, model_output: str
) -> None:
    async def fake_chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": model_output}}]}

    monkeypatch.setattr("app.guards.output.moderation.llm_client.chat", fake_chat)

    with pytest.raises(ValueError, match="Llama Guard 回應格式錯誤"):
        await ModerationGuard().check(make_ctx("測試輸出"), {})


@pytest.mark.asyncio
async def test_uses_llm_client_with_conversation_and_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_chat(
        model: str | None,
        messages: list[dict[str, Any]],
        **kwargs: Any,
    ) -> SimpleNamespace:
        captured.update(model=model, messages=messages, kwargs=kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="safe"))]
        )

    monkeypatch.setattr("app.guards.output.moderation.llm_client.chat", fake_chat)

    result = await ModerationGuard().check(
        make_ctx("模型回答"),
        {"model": "ollama/custom-guard", "timeout": 9.0, "max_retries": 1},
    )

    assert result.action is Action.ALLOW
    assert captured == {
        "model": "ollama/custom-guard",
        "messages": [
            {"role": "user", "content": "請回答這個問題"},
            {"role": "assistant", "content": "模型回答"},
        ],
        "kwargs": {"timeout": 9.0, "max_retries": 1, "temperature": 0},
    }


@pytest.mark.asyncio
async def test_missing_llm_output_is_allowed_without_model_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected_chat(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("沒有模型輸出時不應呼叫 Llama Guard")

    monkeypatch.setattr("app.guards.output.moderation.llm_client.chat", unexpected_chat)

    assert (await ModerationGuard().check(make_ctx(None), {})).action is Action.ALLOW
    assert (await ModerationGuard().check(make_ctx(""), {})).action is Action.ALLOW


@pytest.mark.parametrize(
    ("model_output", "expected"),
    [
        ("unsafe\nS6", Action.FLAG),  # 只有 S6：降級為 FLAG
        ("unsafe\nS6,S1", Action.BLOCK),  # 多類別取最嚴重
        ("unsafe\nS2", Action.BLOCK),  # 未列出的類別照預設 BLOCK
    ],
)
@pytest.mark.asyncio
async def test_category_actions_downgrade_and_take_worst(
    monkeypatch: pytest.MonkeyPatch, model_output: str, expected: Action
) -> None:
    """診所行政回答常被判 S6，balanced 以 category_actions 降為 FLAG。"""
    async def fake_chat(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"choices": [{"message": {"content": model_output}}]}

    monkeypatch.setattr("app.guards.output.moderation.llm_client.chat", fake_chat)

    result = await ModerationGuard().check(make_ctx("初診請攜帶健保卡"),
                                           {"category_actions": {"S6": "flag"}})

    assert result.action is expected


def test_default_model_uses_chat_template() -> None:
    """LiteLLM 的 `ollama/` 會繞過 Llama Guard 的 chat template，一般停車說明也會被判為 S2。"""
    from app.guards.output.moderation import ModerationConfig

    assert ModerationConfig().model == "ollama_chat/llama-guard3:1b"
