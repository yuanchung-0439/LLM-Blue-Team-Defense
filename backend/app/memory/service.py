"""記憶寫入、查詢及刪除。"""

from datetime import UTC, datetime, timedelta
from math import isfinite
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Memory, User
from app.schemas.memory import MemoryKind, MemoryResponse
from app.services import llm_client
from app.services.audit_log import write_audit_log
from app.services.redaction import redact_for_storage


class MemoryEmbeddingError(RuntimeError):
    """向量服務失敗或回傳無效的向量。"""


async def embedding(content: str) -> list[float]:
    try:
        vector = await llm_client.embed(content)
    except Exception as exc:
        raise MemoryEmbeddingError("記憶向量化失敗") from exc
    if len(vector) != 1024 or not all(isfinite(value) for value in vector) or not any(vector):
        raise MemoryEmbeddingError("記憶向量必須是 1024 維的有限非零向量")
    return vector


async def create_memory(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    content: str,
    ttl_days: int | None,
    actor_id: UUID | None,
) -> Memory:
    masked = await redact_for_storage(content) or ""
    memory = Memory(
        tenant_id=tenant_id, user_id=user_id, content=masked,
        kind="user" if user_id is not None else "example",
        source="chat" if user_id is not None else "flywheel",
        embedding=await embedding(masked),
        expires_at=datetime.now(UTC) + timedelta(days=ttl_days) if ttl_days else None,
    )
    session.add(memory)
    await session.flush()
    await log_change(session, memory, "memory.create", actor_id, created=True)
    return memory


async def log_change(
    session: AsyncSession, memory: Memory, action: str, actor_id: UUID | None,
    *, created: bool = False,
) -> None:
    metadata = {
        "tenant_id": memory.tenant_id, "kind": memory.kind, "user_id": memory.user_id,
        "source": memory.source, "expires_at": memory.expires_at,
    }
    await write_audit_log(
        session, actor_id=actor_id, action=action, target_type="memory", target_id=memory.id,
        before=None if created else metadata, after=metadata if created else None,
    )


def memory_query(
    tenant_id: UUID, *, kind: MemoryKind | None = None, user_id: UUID | None = None,
) -> Select[Memory, str]:
    query = (
        select(Memory, User.username)
        .outerjoin(User, (User.id == Memory.user_id) & (User.tenant_id == Memory.tenant_id))
        .where(Memory.tenant_id == tenant_id)
    )
    if kind:
        query = query.where(Memory.kind == kind)
    if user_id:
        query = query.where(Memory.user_id == user_id)
    return query


def response(memory: Memory, username: str | None) -> MemoryResponse:
    return MemoryResponse.model_validate({**vars(memory), "username": username})


async def delete_memory(
    session: AsyncSession, tenant_id: UUID, memory_id: UUID, actor_id: UUID,
    *, owner_id: UUID | None = None,
) -> None:
    query = select(Memory).where(Memory.tenant_id == tenant_id, Memory.id == memory_id)
    if owner_id is not None:
        query = query.where(Memory.kind == "user", Memory.user_id == owner_id)
    memory = await session.scalar(query.with_for_update())
    if memory is None:
        raise HTTPException(status_code=404, detail="找不到記憶")
    await session.delete(memory)
    await log_change(session, memory, "memory.delete", actor_id)
    await session.commit()
