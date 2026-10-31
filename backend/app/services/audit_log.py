"""管理端寫入動作的不可變稽核紀錄服務。"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog

__all__ = ["write_audit_log"]


async def write_audit_log(
    session: AsyncSession,
    *,
    actor_id: UUID | None,
    action: str,
    target_type: str,
    target_id: object | None,
    before: Mapping[str, object] | None,
    after: Mapping[str, object] | None,
) -> AuditLog:
    """把管理操作加入目前交易；呼叫端負責與實際變更一併 commit。"""
    row = AuditLog(
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        before=_snapshot(before),
        after=_snapshot(after),
    )
    session.add(row)
    await session.flush()
    return row


def _snapshot(value: Mapping[str, object] | None) -> dict[str, object] | None:
    if value is None:
        return None
    encoded = jsonable_encoder(deepcopy(dict(value)))
    if not isinstance(encoded, dict):
        raise TypeError("稽核快照必須是 JSON object")
    return encoded
