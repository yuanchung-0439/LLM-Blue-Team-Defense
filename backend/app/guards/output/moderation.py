"""透過 Ollama Llama Guard 3 檢查模型輸出內容安全。"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import Field

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.services import llm_client

__all__ = ["ModerationConfig", "ModerationGuard", "parse_llama_guard_response"]

CATEGORY_PATTERN = re.compile(r"\bS\d+\b", re.IGNORECASE)
logger = logging.getLogger(__name__)


class ModerationConfig(GuardConfig):
    """Llama Guard 3 模型與重試設定。"""

    model: str = "ollama_chat/llama-guard3:1b"
    max_retries: int = Field(default=0, ge=0)
    timeout: float = Field(default=10.0, gt=0)
    category_actions: dict[str, Action] = Field(default_factory=dict)
    """類別 → 動作（例：`{"S6": "flag"}`）；未列出的類別照 `action`（預設 BLOCK）。
    診所行政回答常被判為 S6（專業建議），balanced 降為 FLAG 進待審。"""


class ModerationGuard(BaseGuard):
    name = "output.moderation"
    stage = Stage.OUTPUT
    ConfigModel = ModerationConfig

    async def load(self) -> None:
        """預熱模型（ADR-6），避免第一個請求承擔冷啟動；失敗只記錄，不影響 Guard 載入。"""
        try:
            await llm_client.chat(
                ModerationConfig().model,
                [{"role": "user", "content": "hi"}],
                timeout=120.0,
                max_retries=0,
                max_tokens=1,
            )
        except Exception:
            logger.warning("Llama Guard 預熱失敗，第一次請求可能較慢", exc_info=True)

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = self.parse_config(cfg)
        assert isinstance(config, ModerationConfig)
        if not ctx.llm_output:
            return self.result(Action.ALLOW)

        response = await llm_client.chat(
            config.model,
            [
                {"role": "user", "content": ctx.current_text},
                {"role": "assistant", "content": ctx.llm_output},
            ],
            timeout=config.timeout,
            max_retries=config.max_retries,
            temperature=0,
        )
        verdict, categories = parse_llama_guard_response(_extract_content(response))
        if verdict == "safe":
            return self.result(Action.ALLOW)
        default = config.action or Action.BLOCK
        action = Action.worst(*(config.category_actions.get(c, default) for c in categories))
        return self.result(
            action,
            reasons=[f"unsafe:{','.join(categories)}"],
            findings=[
                {"type": "content_safety", "category": category}
                for category in categories
            ],
        )


def parse_llama_guard_response(content: str) -> tuple[str, list[str]]:
    """嚴格解析 `safe` 或 `unsafe` 加 S 類別代碼，拒絕含糊回應。"""
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if len(lines) == 1 and lines[0].casefold() == "safe":
        return "safe", []
    if lines and lines[0].casefold() == "unsafe":
        categories = list(
            dict.fromkeys(match.upper() for match in CATEGORY_PATTERN.findall(" ".join(lines[1:])))
        )
        if categories:
            return "unsafe", categories
    raise ValueError("Llama Guard 回應格式錯誤")


def _extract_content(response: Any) -> str:
    """從 LiteLLM dict 或 ModelResponse 取出第一個文字回應。"""
    choices = response.get("choices") if isinstance(response, Mapping) else getattr(
        response, "choices", None
    )
    if not isinstance(choices, Sequence) or isinstance(choices, (str, bytes)) or not choices:
        raise ValueError("Llama Guard 回應格式錯誤")
    choice = choices[0]
    message = choice.get("message") if isinstance(choice, Mapping) else getattr(
        choice, "message", None
    )
    content = message.get("content") if isinstance(message, Mapping) else getattr(
        message, "content", None
    )
    if not isinstance(content, str):
        raise ValueError("Llama Guard 回應格式錯誤")
    return content
