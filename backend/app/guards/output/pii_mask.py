"""重用 DLP PII analyzer，遮罩模型輸出中的個人資料。"""

from __future__ import annotations

from typing import Any

from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.guards.dlp.pii import PIIConfig, PIIGuard
from app.pipeline.context import GuardContext

__all__ = ["OutputPIIGuard"]


class OutputPIIGuard(BaseGuard):
    """以與輸入層相同的辨識器與遮罩規則檢查模型輸出。"""

    name = "output.pii"
    stage = Stage.OUTPUT
    ConfigModel = PIIConfig

    def __init__(self, pii_guard: PIIGuard | None = None) -> None:
        self.pii_guard = pii_guard or PIIGuard()

    async def load(self) -> None:
        await self.pii_guard.load()

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        if not ctx.llm_output:
            return self.result(Action.ALLOW)
        output_ctx = ctx.model_copy(
            update={"original_text": ctx.llm_output, "revisions": []}
        )
        delegated = await self.pii_guard.check(output_ctx, cfg)
        return self.result(
            delegated.action,
            score=delegated.score,
            reasons=delegated.reasons,
            findings=delegated.findings,
            modified_text=delegated.modified_text,
        )
