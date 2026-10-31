"""管理操作稽核服務測試。"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from unittest.mock import AsyncMock, Mock
from uuid import UUID

import pytest

from app.db.models import AuditLog
from app.services.audit_log import write_audit_log


@pytest.mark.asyncio
async def test_write_audit_log_adds_before_and_after_without_commit() -> None:
    session = Mock()
    session.flush = AsyncMock()
    actor_id = UUID("10000000-0000-0000-0000-000000000001")

    row = await write_audit_log(
        session,
        actor_id=actor_id,
        action="policy.update",
        target_type="policy",
        target_id="20000000-0000-0000-0000-000000000002",
        before={"enabled": False},
        after={"enabled": True},
    )

    assert isinstance(row, AuditLog)
    assert row.actor_id == actor_id
    assert row.action == "policy.update"
    assert row.target_type == "policy"
    assert row.target_id == "20000000-0000-0000-0000-000000000002"
    assert row.before == {"enabled": False}
    assert row.after == {"enabled": True}
    session.add.assert_called_once_with(row)
    session.flush.assert_awaited_once_with()
    session.commit.assert_not_called()


@pytest.mark.asyncio
async def test_write_audit_log_copies_snapshots_before_storing() -> None:
    session = Mock()
    session.flush = AsyncMock()
    before = {"name": "原名稱"}
    after = {"name": "新名稱"}

    row = await write_audit_log(
        session,
        actor_id=None,
        action="dictionary.update",
        target_type="dictionary",
        target_id=None,
        before=before,
        after=after,
    )
    before["name"] = "事後竄改"
    after["name"] = "事後竄改"

    assert row.before == {"name": "原名稱"}
    assert row.after == {"name": "新名稱"}


@pytest.mark.asyncio
async def test_write_audit_log_normalizes_json_values() -> None:
    class State(StrEnum):
        ENABLED = "enabled"

    session = Mock()
    session.flush = AsyncMock()
    target_id = UUID("20000000-0000-0000-0000-000000000002")

    row = await write_audit_log(
        session,
        actor_id=None,
        action="policy.activate",
        target_type="policy",
        target_id=target_id,
        before=None,
        after={
            "version_id": target_id,
            "activated_at": datetime(2026, 10, 21, 9, 30, tzinfo=UTC),
            "state": State.ENABLED,
        },
    )

    assert row.after == {
        "version_id": str(target_id),
        "activated_at": "2026-10-21T09:30:00+00:00",
        "state": "enabled",
    }
