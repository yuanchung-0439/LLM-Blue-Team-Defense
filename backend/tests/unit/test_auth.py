"""登入、JWT、角色與 Gateway 呼叫者測試。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.deps import AuthenticatedCaller, get_caller, get_current_user, require_role
from app.core.security import (
    LoginRateLimiter,
    create_access_token,
    hash_api_key,
    hash_password,
    verify_password,
)


class FakeSession:
    """依序回傳預先放入的 scalar 結果。"""

    def __init__(self, *values: object) -> None:
        self.values = list(values)

    async def scalar(self, statement: object) -> object:
        del statement
        return self.values.pop(0) if self.values else None


    async def execute(self, statement: object) -> SimpleNamespace:
        row = await self.scalar(statement)
        return SimpleNamespace(one_or_none=lambda: row)


def test_password_hash_round_trip_and_bcrypt_limit() -> None:
    hashed = hash_password("測試密碼-安全")

    assert verify_password("測試密碼-安全", hashed)
    assert not verify_password("錯誤密碼", hashed)
    with pytest.raises(ValueError, match="72 bytes"):
        hash_password("密" * 25)


@pytest.mark.asyncio
async def test_valid_jwt_returns_current_user() -> None:
    user = SimpleNamespace(id=uuid4(), tenant_id=uuid4(), username="admin", role="admin")
    token = create_access_token(
        subject=str(user.id), role=user.role, tenant_id=str(user.tenant_id)
    )

    current = await get_current_user(token=token, session=FakeSession(user))  # type: ignore[arg-type]

    assert current is user  # type: ignore[comparison-overlap]


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [None, ""])
async def test_missing_token_returns_401(token: str | None) -> None:
    with pytest.raises(HTTPException) as error:
        await get_current_user(token=token, session=FakeSession())  # type: ignore[arg-type]
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_expired_token_returns_401() -> None:
    token = create_access_token(
        subject=str(uuid4()),
        role="admin",
        tenant_id=str(uuid4()),
        expires_delta=timedelta(seconds=-1),
    )

    with pytest.raises(HTTPException) as error:
        await get_current_user(token=token, session=FakeSession())  # type: ignore[arg-type]
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_role_requirement_returns_403() -> None:
    dependency = require_role("admin")
    user = SimpleNamespace(role="analyst")

    with pytest.raises(HTTPException) as error:
        await dependency(user)  # type: ignore[arg-type]
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_gateway_accepts_sha256_api_key() -> None:
    key = "sk-bt-fake-key-for-unit-test"
    record = SimpleNamespace(
        id=uuid4(), tenant_id=uuid4(), user_id=uuid4(), key_hash=hash_api_key(key)
    )

    session = FakeSession((record, "analyst"))
    caller = await get_caller(token=key, session=session)  # type: ignore[arg-type]

    assert caller == AuthenticatedCaller(
        user_id=str(record.user_id),
        tenant_id=str(record.tenant_id),
        api_key_id=str(record.id),
        role="analyst",
    )


def test_login_rate_limiter_blocks_sixth_failure() -> None:
    current = datetime(2026, 10, 20, tzinfo=UTC)
    limiter = LoginRateLimiter(clock=lambda: current)

    for _ in range(5):
        limiter.record_failure("admin")

    assert limiter.retry_after("admin") == 300
    limiter.reset("admin")
    assert limiter.retry_after("admin") == 0
