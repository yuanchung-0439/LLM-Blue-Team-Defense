"""管理端檢視工具呼叫紀錄。"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.core.deps import Session, require_role
from app.db.models import ToolCall, User
from app.schemas.tool import ToolCallPage, ToolStatus
from app.tools import service

router = APIRouter(prefix="/api/v1/tool-calls", tags=["tool-calls"])
Reader = Annotated[User, Depends(require_role("admin", "analyst"))]


@router.get("")
async def list_tool_calls(
    session: Session, actor: Reader, status: ToolStatus | None = None,
    user_id: UUID | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> ToolCallPage:
    query = select(ToolCall).where(ToolCall.tenant_id == actor.tenant_id)
    if user_id is not None:
        query = query.where(ToolCall.user_id == user_id)
    return await service.page(session, service.filter_status(query, status), limit, cursor)
