"""待確認工具呼叫的查詢、確認與拒絕。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ToolCall
from app.schemas.tool import ToolCallDetail, ToolCallPage

CONFIRM_WINDOW = timedelta(minutes=15)
"""待確認的工具呼叫超過這段時間未處理即視為過期。"""


def effective_status(row: ToolCall, now: datetime | None = None) -> str:
    if row.status == "pending" and row.created_at + CONFIRM_WINDOW <= (now or datetime.now(UTC)):
        return "expired"
    return row.status


def detail(row: ToolCall) -> ToolCallDetail:
    status = effective_status(row)
    return ToolCallDetail(
        id=row.id, name=row.name, status=status, reasons=row.reasons,
        user_id=row.user_id, request_id=row.request_id, arguments=row.arguments,
        result=row.result, created_at=row.created_at, decided_at=row.decided_at,
        expires_at=row.created_at + CONFIRM_WINDOW if row.status == "pending" else None,
    )


def filter_status(query: Select[Any], status: str | None) -> Select[Any]:
    """依顯示狀態過濾；pending 與 expired 由建立時間判斷。"""
    if status is None:
        return query
    deadline = datetime.now(UTC) - CONFIRM_WINDOW
    if status == "pending":
        return query.where(ToolCall.status == "pending", ToolCall.created_at > deadline)
    if status == "expired":
        return query.where(or_(
            ToolCall.status == "expired",
            and_(ToolCall.status == "pending", ToolCall.created_at <= deadline),
        ))
    return query.where(ToolCall.status == status)


async def page(
    session: AsyncSession, query: Select[Any], limit: int, cursor: str | None,
) -> ToolCallPage:
    """依建立時間新到舊分頁；cursor 為上一頁最後一筆的 id。"""
    if cursor is not None:
        anchor = await session.get(ToolCall, UUID(cursor))
        if anchor is not None:
            query = query.where(or_(
                ToolCall.created_at < anchor.created_at,
                and_(ToolCall.created_at == anchor.created_at, ToolCall.id < anchor.id),
            ))
    rows: list[ToolCall] = list((await session.scalars(
        query.order_by(ToolCall.created_at.desc(), ToolCall.id.desc()).limit(limit + 1),
    )).all())
    items = [detail(row) for row in rows[:limit]]
    return ToolCallPage(
        items=items, next_cursor=str(rows[limit - 1].id) if len(rows) > limit else None,
    )


async def owned_pending(
    session: AsyncSession, call_id: UUID, tenant_id: UUID, user_id: UUID,
) -> ToolCall:
    """鎖定呼叫者自己的待確認紀錄；他人的或不存在回 404，已處理或過期回 409。"""
    row = await session.scalar(select(ToolCall).where(
        ToolCall.id == call_id, ToolCall.tenant_id == tenant_id, ToolCall.user_id == user_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="找不到工具呼叫")
    status = effective_status(row)
    if status == "expired" and row.status == "pending":
        row.status = "expired"
        row.decided_at = datetime.now(UTC)
        await session.commit()
    if status != "pending":
        raise HTTPException(status_code=409, detail="工具呼叫已處理或已過期")
    return row
