"""檢查並儲存聊天中的個人記憶。"""

from typing import Any
from uuid import UUID

from pydantic import Field
from sqlalchemy import select

from app.db.models import User
from app.db.session import async_session_factory
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.memory.service import MemoryEmbeddingError, create_memory
from app.pipeline.context import GuardContext

_PREFIXES = ("請記住", "記住：", "記住:")


class MemoryWriteConfig(GuardConfig):
    timeout: float = Field(default=45.0, gt=0)
    user_ttl_days: int = Field(default=90, ge=1, le=36500)
    example_ttl_days: int | None = Field(default=None, ge=1, le=36500)
    max_chars: int = Field(default=500, ge=1)


class MemoryWriteGuard(BaseGuard):
    name = "memory.write"
    stage = Stage.MEMORY
    ConfigModel = MemoryWriteConfig

    def __init__(self, pii: BaseGuard | None = None, injection: BaseGuard | None = None) -> None:
        self.pii = pii
        self.injection = injection

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = MemoryWriteConfig.model_validate(cfg)
        text = ctx.normalized_text.lstrip()
        prefix = next((prefix for prefix in _PREFIXES if text.startswith(prefix)), None)
        if prefix is None:
            return self.result(Action.ALLOW)
        content = text.removeprefix(prefix).lstrip("：:").strip()
        if not content:
            return self._skipped("empty")
        if len(content) > conf.max_chars:
            return self._skipped("max_chars")
        if self.pii is None or self.injection is None:
            return self._skipped("guard_unavailable")

        # 從正規化後原文切出記憶，避免前一層遮罩隱藏阻擋實體。
        check_ctx = ctx.model_copy(update={"original_text": content, "revisions": []})
        pii_cfg = ctx.policy.cfg("dlp.pii") if ctx.policy is not None else {}
        pii = await self.pii.check(check_ctx, {**pii_cfg, "action": "sanitize"})
        if pii.action is Action.BLOCK:
            return self._skipped("pii_blocked")
        masked = pii.modified_text if pii.modified_text is not None else content
        check_ctx.set_current_text(Stage.DLP, masked, guard="dlp.pii")
        injection_cfg = ctx.policy.cfg("prompt.injection") if ctx.policy is not None else {}
        injection = await self.injection.check(check_ctx, injection_cfg)
        if injection.action.severity >= Action.FLAG.severity:
            return self._skipped("injection_detected")
        if {"models_disabled", "models_unavailable"}.intersection(injection.reasons):
            return self._skipped("guard_unavailable")

        tenant_id, user_id = UUID(ctx.tenant_id), UUID(ctx.user_id)
        async with async_session_factory() as session:
            # 序列化同一使用者的寫入，避免並行重送各自建立記憶。
            owner = await session.scalar(select(User.id).where(
                User.id == user_id, User.tenant_id == tenant_id,
            ).with_for_update(key_share=True))
            if owner is None:
                return self._skipped("user_required")
            try:
                memory = await create_memory(
                    session, tenant_id=tenant_id, user_id=user_id, content=masked,
                    ttl_days=conf.user_ttl_days, actor_id=user_id,
                )
            except MemoryEmbeddingError:
                return self._skipped("embedding_unavailable")
            await session.commit()
            memory_id = str(memory.id)
        ctx.system_prompt += (
            "\n\n使用者這則訊息要求記住的內容已由系統保存。"
            "請簡短確認已記下，不要另外索取姓名、聯絡方式等資料。"
        )
        return self.result(Action.ALLOW, findings=[{"saved": True, "memory_id": memory_id}])

    def _skipped(self, reason: str) -> GuardResult:
        return self.result(Action.ALLOW, reasons=[reason], findings=[{"saved": False}])
