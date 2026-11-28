"""API Key 建立、列表與撤銷測試。"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.admin.api_keys import ApiKeyCreate, create_api_key, list_api_keys, revoke_api_key
from app.core.deps import get_caller
from app.db.models import AuditLog


class FakeSession:
    def __init__(
        self,
        *,
        scalar: object = None,
        rows: list[tuple[object, str | None]] | None = None,
        respect_revocation: bool = False,
    ) -> None:
        self.scalar_value = scalar
        self.rows = rows or []
        self.respect_revocation = respect_revocation
        self.added: list[object] = []
        self.commits = 0

    def add(self, value: object) -> None:
        self.added.append(value)

    async def flush(self) -> None:
        for item in self.added:
            if getattr(item, "id", None) is None:
                item.id = uuid4()  # type: ignore[attr-defined]
            if getattr(item, "created_at", None) is None:
                item.created_at = datetime.now(UTC)  # type: ignore[attr-defined]

    async def commit(self) -> None:
        self.commits += 1

    async def scalar(self, statement: object) -> object:
        del statement
        if self.respect_revocation and getattr(self.scalar_value, "revoked_at", None) is not None:
            return None
        return self.scalar_value

    async def execute(self, statement: object) -> SimpleNamespace:
        record = await self.scalar(statement)
        row = (record, None) if record is not None else None
        return SimpleNamespace(one_or_none=lambda: row, all=lambda: self.rows)


def admin() -> SimpleNamespace:
    return SimpleNamespace(id=uuid4(), tenant_id=uuid4(), role="admin")


@pytest.mark.asyncio
async def test_create_returns_plaintext_once_and_stores_only_hash() -> None:
    user = admin()
    session = FakeSession()

    response = await create_api_key(ApiKeyCreate(), session, user)  # type: ignore[arg-type]

    stored = session.added[0]
    assert response.key.startswith("sk-bt-")
    assert response.prefix == response.key[:12]
    assert response.key not in repr(stored)
    assert stored.key_hash != response.key  # type: ignore[attr-defined]
    assert stored.tenant_id == user.tenant_id  # type: ignore[attr-defined]
    assert stored.user_id == user.id  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_list_exposes_prefix_but_never_hash() -> None:
    user = admin()
    record = SimpleNamespace(
        id=uuid4(), name=None, user_id=user.id, key_prefix="sk-bt-ab12cd", rate_limit_rpm=60,
        daily_token_budget=None, revoked_at=None, created_at=datetime.now(UTC)
    )

    response = await list_api_keys(FakeSession(rows=[(record, "admin")]), user)  # type: ignore[arg-type]

    assert response[0].prefix == "sk-bt-ab12cd"
    assert response[0].owner_username == "admin"
    assert response[0].user_id == user.id
    assert "key_hash" not in response[0].model_dump()


@pytest.mark.asyncio
async def test_revoke_sets_timestamp_and_revoked_key_is_unauthorized() -> None:
    user = admin()
    record = SimpleNamespace(id=uuid4(), tenant_id=user.tenant_id, revoked_at=None,
                             name="門診服務", key_prefix="sk-bt-fake00")
    session = FakeSession(scalar=record, respect_revocation=True)

    await revoke_api_key(record.id, session, user)  # type: ignore[arg-type]

    assert record.revoked_at is not None
    assert session.commits == 1
    (log,) = [a for a in session.added if isinstance(a, AuditLog)]
    assert log.action == "api_key.revoke" and "key_hash" not in (log.after or {})
    with pytest.raises(HTTPException) as error:
        await get_caller(token="sk-bt-revoked-fake-key", session=session)  # type: ignore[arg-type]
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_revoke_unknown_key_returns_404() -> None:
    with pytest.raises(HTTPException) as error:
        await revoke_api_key(uuid4(), FakeSession(), admin())  # type: ignore[arg-type]
    assert error.value.status_code == 404
