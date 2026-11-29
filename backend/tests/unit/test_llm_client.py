"""LiteLLM client 的重試、串流與備援測試。"""

import os
from unittest.mock import AsyncMock

import pytest

os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://blueteam:change-me@localhost:5432/blueteam"
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-only-placeholder-secret-at-least-32-bytes")
os.environ.setdefault("PII_SALT", "test-only-placeholder-salt")

from app.core.config import settings  # noqa: E402
from app.services import llm_client  # noqa: E402


@pytest.mark.asyncio
async def test_chat_calls_ollama_with_timeout_and_preserves_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = {"choices": [{"message": {"content": "你好"}}], "usage": {"total_tokens": 3}}
    completion = AsyncMock(return_value=response)
    monkeypatch.setattr("app.services.llm_client.litellm.acompletion", completion)

    result = await llm_client.chat(
        "ollama/llama3.1:8b",
        [{"role": "user", "content": "嗨"}],
        timeout=12.5,
    )

    assert result is response
    completion.assert_awaited_once_with(
        model="ollama/llama3.1:8b",
        messages=[{"role": "user", "content": "嗨"}],
        api_base=settings.ollama_base_url,
        stream=False,
        timeout=12.5,
    )


@pytest.mark.asyncio
async def test_chat_retries_primary_then_returns_success(monkeypatch: pytest.MonkeyPatch) -> None:
    completion = AsyncMock(side_effect=[TimeoutError("slow"), {"usage": {"total_tokens": 1}}])
    monkeypatch.setattr("app.services.llm_client.litellm.acompletion", completion)

    result = await llm_client.chat(
        "openai/test-model",
        [{"role": "user", "content": "test"}],
        max_retries=1,
        retry_delay=0,
    )

    assert result["usage"]["total_tokens"] == 1
    assert completion.await_count == 2


@pytest.mark.asyncio
async def test_chat_switches_to_fallback_after_primary_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    completion = AsyncMock(side_effect=[RuntimeError("primary down"), {"model": "backup"}])
    monkeypatch.setattr("app.services.llm_client.litellm.acompletion", completion)

    result = await llm_client.chat(
        "openai/primary",
        [{"role": "user", "content": "test"}],
        max_retries=0,
        fallback_model="ollama/qwen2.5:7b",
    )

    assert result == {"model": "backup"}
    assert [call.kwargs["model"] for call in completion.await_args_list] == [
        "openai/primary",
        "ollama/qwen2.5:7b",
    ]
    assert completion.await_args_list[1].kwargs["api_base"] == settings.ollama_base_url


@pytest.mark.asyncio
async def test_chat_passes_stream_flag_and_extra_parameters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = object()
    completion = AsyncMock(return_value=stream)
    monkeypatch.setattr("app.services.llm_client.litellm.acompletion", completion)

    result = await llm_client.chat(
        None,
        [{"role": "user", "content": "test"}],
        stream=True,
        temperature=0,
    )

    assert result is stream
    await_args = completion.await_args
    assert await_args is not None
    assert await_args.kwargs["model"] == settings.default_model
    assert await_args.kwargs["stream"] is True
    assert await_args.kwargs["temperature"] == 0


@pytest.mark.asyncio
async def test_ollama_chat_models_use_local_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    """`ollama_chat/` 走模型自己的 chat template（Llama Guard 依賴），一樣要指向本機 Ollama。"""
    completion = AsyncMock(return_value={"choices": [{"message": {"content": "safe"}}]})
    monkeypatch.setattr("app.services.llm_client.litellm.acompletion", completion)

    await llm_client.chat("ollama_chat/llama-guard3:1b", [{"role": "user", "content": "嗨"}])

    assert completion.await_args is not None
    assert completion.await_args.kwargs["api_base"] == settings.ollama_base_url
