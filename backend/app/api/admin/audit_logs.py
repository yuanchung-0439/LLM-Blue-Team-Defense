"""管理端稽核紀錄與篩選選項。"""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Text, cast, func, select

from app.core.deps import Session, require_role
from app.db.models import AuditLog, ToolCall, User

router = APIRouter(prefix="/api/v1/audit-logs", tags=["audit-logs"])
AdminUser = Annotated[User, Depends(require_role("admin"))]


class AuditLogItem(BaseModel):
    id: int
    actor_id: UUID | None
    actor_username: str | None
    action: str
    target_type: str
    target_id: str | None
    before: dict[str, object] | None
    after: dict[str, object] | None
    created_at: datetime


class AuditLogPage(BaseModel):
    items: list[AuditLogItem]
    next_cursor: str | None


class AuditLogFacets(BaseModel):
    actions: list[str]
    target_types: list[str]


def _tenant_scope(tenant_id: UUID) -> ColumnElement[bool]:
    # 系統紀錄依記憶快照或關聯工具呼叫確認租戶。
    memory_tenant = func.coalesce(
        AuditLog.after["tenant_id"].astext, AuditLog.before["tenant_id"].astext,
    )
    tool_exists = (
        select(ToolCall.id)
        .where(ToolCall.tenant_id == tenant_id, cast(ToolCall.id, Text) == AuditLog.target_id)
        .exists()
    )
    system_scope = (
        ((AuditLog.target_type == "memory") & (memory_tenant == str(tenant_id)))
        | ((AuditLog.target_type == "tool_call") & tool_exists)
    )
    return (User.tenant_id == tenant_id) | (AuditLog.actor_id.is_(None) & system_scope)


def _with_timezone(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


@router.get("", response_model=AuditLogPage)
async def list_audit_logs(
    session: Session,
    current_user: AdminUser,
    action: str | None = None,
    target_type: str | None = None,
    actor_id: UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> AuditLogPage:
    """按 ID 由新到舊讀取同租戶稽核紀錄。"""
    query = (
        select(AuditLog, User.username)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(_tenant_scope(current_user.tenant_id))
    )
    if action is not None:
        query = query.where(
            AuditLog.action.startswith(action, autoescape=True)
            if action.endswith(".") else AuditLog.action == action
        )
    if target_type is not None:
        query = query.where(AuditLog.target_type == target_type)
    if actor_id is not None:
        query = query.where(AuditLog.actor_id == actor_id)
    if since is not None:
        query = query.where(AuditLog.created_at >= _with_timezone(since))
    if until is not None:
        query = query.where(AuditLog.created_at <= _with_timezone(until))
    if cursor is not None:
        query = query.where(AuditLog.id < cursor)
    rows = (await session.execute(query.order_by(AuditLog.id.desc()).limit(limit + 1))).all()

    items = [
        AuditLogItem(
            id=row.id, actor_id=row.actor_id, actor_username=username, action=row.action,
            target_type=row.target_type, target_id=row.target_id, before=row.before,
            after=row.after, created_at=row.created_at,
        )
        for row, username in rows[:limit]
    ]
    return AuditLogPage(
        items=items, next_cursor=str(items[-1].id) if len(rows) > limit else None,
    )


@router.get("/facets", response_model=AuditLogFacets)
async def list_audit_log_facets(session: Session, current_user: AdminUser) -> AuditLogFacets:
    """列出同租戶曾出現的動作與對象類型。"""
    rows = (await session.execute(
        select(AuditLog.action, AuditLog.target_type)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .where(_tenant_scope(current_user.tenant_id))
        .distinct()
    )).all()
    return AuditLogFacets(
        actions=sorted({action for action, _ in rows}),
        target_types=sorted({target_type for _, target_type in rows}),
    )
