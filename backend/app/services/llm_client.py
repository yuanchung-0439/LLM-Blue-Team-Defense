"""LiteLLM 呼叫封裝：支援串流、逾時、重試與主備援切換。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import litellm

from app.core.config import settings

__all__ = ["chat"]

DEFAULT_TIMEOUT = 60.0
logger = logging.getLogger(__name__)


async def chat(
    model: str | None,
    messages: list[dict[str, Any]],
    *,
    stream: bool = False,
    timeout: float = DEFAULT_TIMEOUT,  # noqa: ASYNC109 - 對外 API 明確接受模型逾時秒數
    max_retries: int = 2,
    retry_delay: float = 0.25,
    fallback_model: str | None = None,
    **kwargs: Any,
) -> Any:
    """呼叫主模型，耗盡重試後可改呼叫一次備援模型。

    LiteLLM 的非串流回應包含 `choices` 與 `usage`；串流時則原樣回傳其 async iterator。
    """
    if max_retries < 0:
        raise ValueError("max_retries 不可小於 0")
    if timeout <= 0:
        raise ValueError("timeout 必須大於 0")
    if retry_delay < 0:
        raise ValueError("retry_delay 不可小於 0")

    primary = model or settings.default_model
    models = [primary]
    if fallback_model is not None and fallback_model != primary:
        models.append(fallback_model)

    last_error: Exception | None = None
    for model_index, candidate in enumerate(models):
        attempts = max_retries + 1 if model_index == 0 else 1
        for attempt in range(attempts):
            try:
                return await litellm.acompletion(
                    model=candidate,
                    messages=messages,
                    api_base=_api_base(candidate),
                    stream=stream,
                    timeout=timeout,
                    **kwargs,
                )
            except Exception as error:
                last_error = error
                if model_index + 1 < len(models) and attempt + 1 == attempts:
                    logger.warning("主模型 %s 呼叫失敗，改用備援模型 %s", candidate, models[-1])
                if attempt + 1 < attempts and retry_delay:
                    await asyncio.sleep(retry_delay * (2**attempt))

    if last_error is None:  # pragma: no cover - models 永遠至少有主模型
        raise RuntimeError("未指定可用模型")
    raise last_error


def _api_base(model: str) -> str | None:
    return settings.ollama_base_url if model.startswith(("ollama/", "ollama_chat/")) else None


async def embed(text: str) -> list[float]:
    """以設定的模型向量化已遮罩問題。"""
    model = settings.embedding_model
    response = await litellm.aembedding(
        model=model, input=[text], api_base=_api_base(model), timeout=5.0,
    )
    return [float(value) for value in response.data[0]["embedding"]]
