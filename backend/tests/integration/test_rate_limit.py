"""Redis 固定視窗限流整合測試。"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import redis.asyncio as redis
from redis.asyncio import Redis
from redis.exceptions import RedisError

os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://blueteam:change-me@localhost:5432/blueteam"
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-only-placeholder-secret-at-least-32-bytes")
os.environ.setdefault("PII_SALT", "test-only-placeholder-salt")

from app.guards.base import Action  # noqa: E402
from app.guards.input.rate_limit import RateLimitGuard  # noqa: E402
from app.pipeline.context import GuardContext  # noqa: E402


def make_ctx(*, tenant_id: str, user_id: str, tokens: int | None = None) -> GuardContext:
    ctx = GuardContext(
        request_id=f"req-{uuid4()}",
        tenant_id=tenant_id,
        user_id=user_id,
        messages=[{"role": "user", "content": "測試訊息"}],
        original_text="測試訊息",
    )
    if tokens is not None:
        ctx.usage = {"total_tokens": tokens}
    return ctx


@pytest.fixture
async def redis_client() -> AsyncIterator[Redis]:
    client = redis.from_url(  # type: ignore[no-untyped-call]
        os.environ["REDIS_URL"], decode_responses=True
    )
    try:
        await client.ping()
    except RedisError as error:
        await client.aclose()
        pytest.skip(f"Redis 無法連線：{type(error).__name__}")
    try:
        yield client
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_sixty_first_request_is_blocked_with_retry_after(redis_client: Redis) -> None:
    now = datetime(2026, 10, 20, 13, 45, 30, tzinfo=UTC)
    suffix = uuid4().hex
    ctx = make_ctx(tenant_id=f"tenant-{suffix}", user_id=f"user-{suffix}")
    guard = RateLimitGuard(redis_client=redis_client, clock=lambda: now)

    results = [await guard.check(ctx, {"requests_per_minute": 60}) for _ in range(61)]

    assert all(result.action is Action.ALLOW for result in results[:60])
    assert results[60].action is Action.BLOCK
    assert results[60].reasons == ["requests_per_minute:61>60"]
    assert results[60].findings == [
        {"type": "rate_limit", "limit": 60, "actual": 61, "retry_after": 30}
    ]


@pytest.mark.parametrize("request_count", [1, 2, 3])
@pytest.mark.asyncio
async def test_requests_within_limit_are_allowed(
    redis_client: Redis, request_count: int
) -> None:
    now = datetime(2026, 10, 20, 14, 0, tzinfo=UTC)
    suffix = uuid4().hex
    ctx = make_ctx(tenant_id=f"tenant-{suffix}", user_id=f"user-{suffix}")
    guard = RateLimitGuard(redis_client=redis_client, clock=lambda: now)

    results = [
        await guard.check(ctx, {"requests_per_minute": request_count})
        for _ in range(request_count)
    ]

    assert all(result.action is Action.ALLOW for result in results)


@pytest.mark.asyncio
async def test_counter_is_isolated_by_tenant_user_and_minute(redis_client: Redis) -> None:
    now = datetime(2026, 10, 20, 14, 15, tzinfo=UTC)
    suffix = uuid4().hex
    current = [now]
    guard = RateLimitGuard(redis_client=redis_client, clock=lambda: current[0])
    contexts = [
        make_ctx(tenant_id=f"tenant-a-{suffix}", user_id=f"user-a-{suffix}"),
        make_ctx(tenant_id=f"tenant-a-{suffix}", user_id=f"user-b-{suffix}"),
        make_ctx(tenant_id=f"tenant-b-{suffix}", user_id=f"user-a-{suffix}"),
    ]

    assert (await guard.check(contexts[0], {"requests_per_minute": 1})).action is Action.ALLOW
    for bypass_ctx in contexts[1:]:
        assert (await guard.check(bypass_ctx, {"requests_per_minute": 1})).action is Action.ALLOW
    current[0] = now + timedelta(minutes=1)
    assert (await guard.check(contexts[0], {"requests_per_minute": 1})).action is Action.ALLOW


@pytest.mark.asyncio
async def test_daily_token_usage_is_counted_and_blocked(redis_client: Redis) -> None:
    now = datetime(2026, 10, 20, 14, 30, tzinfo=UTC)
    suffix = uuid4().hex
    guard = RateLimitGuard(redis_client=redis_client, clock=lambda: now)
    first = make_ctx(tenant_id=f"tenant-{suffix}", user_id=f"user-{suffix}", tokens=40)
    second = make_ctx(tenant_id=f"tenant-{suffix}", user_id=f"user-{suffix}", tokens=61)

    assert (
        await guard.check(first, {"requests_per_minute": 60, "daily_token_budget": 100})
    ).action is Action.ALLOW
    result = await guard.check(
        second, {"requests_per_minute": 60, "daily_token_budget": 100}
    )

    assert result.action is Action.BLOCK
    assert result.reasons == ["daily_tokens:101>100"]


@pytest.mark.asyncio
async def test_redis_failure_fails_open_and_logs_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    unavailable = redis.from_url(  # type: ignore[no-untyped-call]
        "redis://127.0.0.1:6399/0", socket_connect_timeout=0.05
    )
    guard = RateLimitGuard(redis_client=unavailable)
    ctx = make_ctx(tenant_id="tenant-down", user_id="user-down")

    with caplog.at_level(logging.WARNING):
        result = await guard.check(ctx, {"requests_per_minute": 1})
    await unavailable.aclose()

    assert result.action is Action.ALLOW
    assert result.reasons == ["rate_limit_unavailable"]
    assert "Redis 限流不可用，已 fail-open" in caplog.text
