"""重用 DLP KeywordGuard 實例檢查模型輸出。"""

from __future__ import annotations

from typing import Any

from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.guards.dlp.keyword import KeywordConfig, KeywordGuard
from app.pipeline.context import GuardContext

__all__ = ["OutputKeywordGuard"]


class OutputKeywordGuard(BaseGuard):
    """把輸出文字交給同一個 KeywordGuard automaton。"""

    name = "output.keyword"
    stage = Stage.OUTPUT
    ConfigModel = KeywordConfig

    def __init__(self, keyword_guard: KeywordGuard | None = None) -> None:
        self.keyword_guard = keyword_guard or KeywordGuard()

    async def load(self) -> None:
        await self.keyword_guard.load()

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        if not ctx.llm_output:
            return self.result(Action.ALLOW)
        output_ctx = ctx.model_copy(update={"original_text": ctx.llm_output, "revisions": []})
        delegated = await self.keyword_guard.check(output_ctx, cfg)
        return self.result(
            delegated.action,
            score=delegated.score,
            reasons=delegated.reasons,
            findings=delegated.findings,
            modified_text=delegated.modified_text,
        )
