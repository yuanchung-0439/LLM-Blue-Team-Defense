"""輸入字元、近似 token 與 messages 數量限制。"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import tiktoken
from pydantic import Field

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext

__all__ = ["SizeConfig", "SizeGuard"]

logger = logging.getLogger(__name__)
_UNAVAILABLE_ENCODINGS: set[str] = set()


class SizeConfig(GuardConfig):
    """大小限制；token 數是以 OpenAI tokenizer 估算，非模型精確值。"""

    max_characters: int = Field(default=12_000, gt=0)
    max_tokens: int = Field(default=4_096, gt=0)
    max_messages: int = Field(default=50, gt=0)
    encoding_name: str = "cl100k_base"


class SizeGuard(BaseGuard):
    name = "input.size"
    stage = Stage.INPUT
    ConfigModel = SizeConfig

    def __init__(self) -> None:
        self._encodings: dict[str, tiktoken.Encoding] = {}

    async def load(self) -> None:
        await self._encoding("cl100k_base")

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = self.parse_config(cfg)
        assert isinstance(config, SizeConfig)

        message_texts = _message_texts(ctx)
        character_count = max((len(text) for text in message_texts), default=0)
        token_text = "\n".join(message_texts)
        encoding = await self._encoding(config.encoding_name)
        if encoding is None:
            # 詞表快取缺失且無網路時採 UTF-8 bytes 上界，避免大小限制失效。
            token_count = len(token_text.encode("utf-8"))
        else:
            token_count = len(
                await asyncio.to_thread(encoding.encode, token_text, disallowed_special=())
            )
        measurements = (
            ("characters", character_count, config.max_characters),
            ("tokens", token_count, config.max_tokens),
            ("messages", len(ctx.messages), config.max_messages),
        )
        exceeded = [
            (metric, actual, limit)
            for metric, actual, limit in measurements
            if actual > limit
        ]
        if not exceeded:
            return self.result(Action.ALLOW)

        return self.result(
            Action.BLOCK,
            reasons=[f"{metric}:{actual}>{limit}" for metric, actual, limit in exceeded],
            findings=[
                {"type": "size_limit", "metric": metric, "actual": actual, "limit": limit}
                for metric, actual, limit in exceeded
            ],
        )

    async def _encoding(self, name: str) -> tiktoken.Encoding | None:
        encoding = self._encodings.get(name)
        if encoding is not None:
            return encoding
        if name in _UNAVAILABLE_ENCODINGS:
            return None
        try:
            encoding = await asyncio.to_thread(tiktoken.get_encoding, name)
        except Exception:
            _UNAVAILABLE_ENCODINGS.add(name)
            logger.warning("tiktoken 詞表無法載入，改用 UTF-8 bytes 估算：%s", name)
            return None
        self._encodings[name] = encoding
        return encoding


def _message_texts(ctx: GuardContext) -> list[str]:
    """取出完整對話，並以正規化後文字取代最後一則 user 文字。"""
    contents = [message.get("content") for message in ctx.messages]
    last_user = next(
        (
            index
            for index in range(len(ctx.messages) - 1, -1, -1)
            if ctx.messages[index].get("role") == "user"
        ),
        None,
    )
    if last_user is not None:
        contents[last_user] = ctx.current_text
    return [
        content
        if isinstance(content, str)
        else json.dumps(content, ensure_ascii=False, separators=(",", ":"))
        for content in contents
        if content is not None
    ]
