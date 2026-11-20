"""清除過期記憶並記錄稽核。"""

from typing import Any

from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.db.models import Memory
from app.db.session import async_session_factory
from app.memory.service import log_change


async def purge_expired(session: AsyncSession) -> int:
    """在目前交易刪除到期記憶，由呼叫端提交。"""
    rows = await session.scalars(
        delete(Memory).where(Memory.expires_at <= func.now())
        .returning(Memory).options(defer(Memory.embedding)),
    )
    memories = rows.all()
    for memory in memories:
        await log_change(session, memory, "memory.expire", None)
    return len(memories)


async def purge_expired_job(ctx: dict[Any, Any]) -> None:
    async with async_session_factory.begin() as session:
        await purge_expired(session)
