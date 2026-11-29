"""稽核讀取、租戶隔離與 API 金鑰摘要契約。"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import AuditLog, Tenant, ToolCall, User
from app.db.session import get_session
from app.main import app

from ._db import require_seeded_db

AUDIT_PATH = "/api/v1/audit-logs"
KEY_PATH = "/api/v1/api-keys"
STAMP = datetime(2026, 11, 15, 12, tzinfo=UTC)


@pytest.fixture
async def db(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn, conn.begin():
            await require_seeded_db(conn)
            factory = async_sessionmaker(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint",
            )
            async with factory() as session:
                async def dependency() -> AsyncIterator[AsyncSession]:
                    yield session

                monkeypatch.setitem(app.dependency_overrides, get_session, dependency)
                yield session
            await conn.rollback()
    finally:
        await engine.dispose()


async def make_user(db: AsyncSession, role: str, tenant: Tenant | None = None) -> User:
    if tenant is None:
        tenant = Tenant(name=str(uuid4()))
    db.add(tenant)
    await db.flush()
    row = User(tenant_id=tenant.id, username=str(uuid4()), password_hash="test", role=role)
    db.add(row)
    await db.flush()
    return row


def client(actor: User) -> AsyncClient:
    token = create_access_token(
        subject=str(actor.id), role=actor.role, tenant_id=str(actor.tenant_id),
    )
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )


async def test_reads_filters_pages_and_facets(db: AsyncSession) -> None:
    admin = await make_user(db, "admin")
    other = await make_user(db, "admin")
    tool = ToolCall(
        tenant_id=admin.tenant_id, user_id=admin.id, request_id="req-test",
        name="get_appointment", arguments={}, status="executed", reasons=[],
    )
    db.add(tool)
    await db.flush()
    own = [
        AuditLog(actor_id=admin.id, action="api_key.create", target_type="api_key",
                 target_id="one", before=None, after={"name": "門診"}, created_at=STAMP),
        AuditLog(actor_id=admin.id, action="api_key.revoke", target_type="api_key",
                 target_id="one", created_at=STAMP),
        AuditLog(actor_id=admin.id, action="policy.update", target_type="policy", created_at=STAMP),
        AuditLog(action="memory.expire", target_type="memory",
                 before={"tenant_id": str(admin.tenant_id)}, created_at=STAMP),
        AuditLog(action="tool.execute", target_type="tool_call", target_id=str(tool.id),
                 created_at=STAMP),
    ]
    db.add_all([
        *own,
        AuditLog(actor_id=other.id, action="external.update", target_type="external"),
        AuditLog(action="memory.foreign", target_type="memory",
                 before={"tenant_id": str(other.tenant_id)}),
        AuditLog(action="system.unscoped", target_type="system"),
        AuditLog(actor_id=other.id, action="api_key.revoke", target_type="api_key"),
    ])
    await db.flush()

    async with client(admin) as http:
        paging: dict[str, int | str] = {"limit": 2}
        entries = []
        while True:
            response = await http.get(AUDIT_PATH, params=paging)
            assert response.status_code == 200, response.text
            page = response.json()
            entries.extend(page["items"])
            if page["next_cursor"] is None:
                break
            assert isinstance(page["next_cursor"], str)
            paging["cursor"] = page["next_cursor"]
            assert len(entries) < len(own)
        assert [item["id"] for item in entries] == [row.id for row in reversed(own)]
        assert entries[0]["actor_username"] is None
        assert entries[-1]["actor_id"] == str(admin.id)
        assert entries[-1]["actor_username"] == admin.username
        assert entries[-1]["after"] == {"name": "門診"}
        assert entries[-1]["before"] is None

        filters = {
            "action": "api_key.", "target_type": "api_key", "actor_id": str(admin.id),
            "since": STAMP.isoformat(), "until": STAMP.isoformat(),
        }
        response = await http.get(AUDIT_PATH, params=filters)
        assert [item["action"] for item in response.json()["items"]] == [
            "api_key.revoke", "api_key.create",
        ]
        for params, actions in [
            ({"action": "api_key.create"}, ["api_key.create"]),
            ({"action": "api%."}, []),
            ({"target_type": "policy"}, ["policy.update"]),
            ({"actor_id": str(other.id)}, []),
            ({"since": "2026-11-16T00:00:00Z"}, []),
            ({"until": "2026-11-14T00:00:00Z"}, []),
        ]:
            response = await http.get(AUDIT_PATH, params=params)
            assert [item["action"] for item in response.json()["items"]] == actions
        invalid: tuple[dict[str, Any], ...] = (
            {"limit": 0},
            {"limit": 201},
            {"cursor": "無效"},
            {"cursor": 2**63},
        )
        for bad in invalid:
            assert (await http.get(AUDIT_PATH, params=bad)).status_code == 422
        assert (await http.get(AUDIT_PATH + "/facets")).json() == {
            "actions": [
                "api_key.create", "api_key.revoke", "memory.expire",
                "policy.update", "tool.execute",
            ],
            "target_types": ["api_key", "memory", "policy", "tool_call"],
        }


@pytest.mark.parametrize("role", ["analyst", "user"])
async def test_audit_reads_require_admin(db: AsyncSession, role: str) -> None:
    actor = await make_user(db, role)
    async with client(actor) as http:
        assert (await http.get(AUDIT_PATH)).status_code == 403
        assert (await http.get(AUDIT_PATH + "/facets")).status_code == 403


async def test_key_name_owner_and_audit_snapshots(db: AsyncSession) -> None:
    tenant = Tenant(name=str(uuid4()))
    admin = await make_user(db, "admin", tenant)
    owner = await make_user(db, "user", tenant)
    async with client(admin) as http:
        for name in ("", "字" * 81):
            assert (await http.post(KEY_PATH, json={"name": name})).status_code == 422
        create = await http.post(KEY_PATH, json={"name": "門診服務", "user_id": str(owner.id)})
        assert create.status_code == 201, create.text
        assert create.json()["name"] == "門診服務"
        key_id = create.json()["id"]

        legacy = await http.post(KEY_PATH, json={})
        assert legacy.status_code == 201
        summaries = {item["id"]: item for item in (await http.get(KEY_PATH)).json()}
        assert summaries[key_id]["name"] == "門診服務"
        assert summaries[key_id]["user_id"] == str(owner.id)
        assert summaries[key_id]["owner_username"] == owner.username
        assert create.json()["key"] not in str(summaries)
        assert summaries[legacy.json()["id"]]["name"] is None
        assert summaries[legacy.json()["id"]]["owner_username"] == admin.username

        assert (await http.delete(f"{KEY_PATH}/{key_id}")).status_code == 204
        entries = (await http.get(AUDIT_PATH, params={"action": "api_key."})).json()["items"]
        revoke, _, created = entries
        assert created["after"]["name"] == "門診服務"
        assert revoke["before"]["name"] == revoke["after"]["name"] == "門診服務"
        assert create.json()["key"] not in str(entries)
