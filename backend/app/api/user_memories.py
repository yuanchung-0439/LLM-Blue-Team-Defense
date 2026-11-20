"""使用者管理自己的對話記憶。"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.core.deps import AuthenticatedCaller, Session, get_caller
from app.db.models import Memory
from app.memory import service
from app.schemas.memory import MemoryResponse

router = APIRouter(prefix="/v1/memories", tags=["memories"])
Caller = Annotated[AuthenticatedCaller, Depends(get_caller)]


@router.get("")
async def list_memories(session: Session, caller: Caller) -> list[MemoryResponse]:
    if caller.user_id == caller.api_key_id:
        return []
    rows = await session.execute(
        service.memory_query(UUID(caller.tenant_id), kind="user", user_id=UUID(caller.user_id))
        .order_by(Memory.created_at.desc(), Memory.id.desc()),
    )
    return [service.response(*row) for row in rows]


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(memory_id: UUID, session: Session, caller: Caller) -> None:
    if caller.user_id == caller.api_key_id:
        raise HTTPException(status_code=404, detail="找不到記憶")
    user_id = UUID(caller.user_id)
    await service.delete_memory(
        session, UUID(caller.tenant_id), memory_id, user_id, owner_id=user_id,
    )
