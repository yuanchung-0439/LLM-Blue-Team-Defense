"""管理端查詢及刪除租戶記憶。"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, tuple_

from app.core.deps import Session, require_role
from app.db.models import Memory, User
from app.memory import service
from app.schemas.memory import MemoryKind, MemoryPage

router = APIRouter(prefix="/api/v1/memories", tags=["memories"])
Operator = Annotated[User, Depends(require_role("admin", "analyst"))]


@router.get("")
async def list_memories(
    session: Session,
    actor: Operator,
    kind: MemoryKind | Literal[""] | None = None,
    user_id: UUID | Literal[""] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | Literal[""] | None = None,
    include_expired: bool = False,
) -> MemoryPage:
    query = service.memory_query(
        actor.tenant_id, kind=kind or None, user_id=user_id or None,
        include_expired=include_expired,
    )
    if cursor:
        previous = await session.scalar(select(Memory).where(
            Memory.tenant_id == actor.tenant_id, Memory.id == cursor,
        ))
        if previous is None:
            raise HTTPException(status_code=422, detail="無效的分頁游標")
        query = query.where(tuple_(Memory.created_at, Memory.id) < (previous.created_at, cursor))
    rows = (await session.execute(
        query.order_by(Memory.created_at.desc(), Memory.id.desc()).limit(limit + 1),
    )).all()
    return MemoryPage(
        items=[service.response(*row) for row in rows[:limit]],
        next_cursor=str(rows[limit - 1][0].id) if len(rows) > limit else None,
    )


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: UUID, session: Session, actor: Operator) -> None:
    await service.delete_memory(session, actor.tenant_id, memory_id, actor.id)
