"""策略引擎整合測試（需要已 seed 的 PostgreSQL 與 Redis；不可用時 skip）。

E12：啟用新策略版本後 2 秒內，下一次取用即為新版本。測試結束會把啟用版本還原。
"""

import asyncio
import time
import uuid
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Policy, PolicyVersion, Tenant
from app.db.session import async_session_factory, engine
from app.guards.registry import discover_guard_classes
from app.policy.engine import PolicyEngine, cache_key
from app.services.pubsub import POLICY_CHANNEL


async def _setup() -> dict[str, Any] | None:
    try:
        async with async_session_factory() as s:
            tenant = await s.scalar(select(Tenant).where(Tenant.name == "default"))
            if tenant is None or tenant.active_policy_version_id is None:
                return None
            latest: dict[str, uuid.UUID] = {}
            for name in ("balanced", "strict", "off"):
                v = await s.scalar(
                    select(PolicyVersion.id).join(Policy, PolicyVersion.policy_id == Policy.id)
                    .where(Policy.tenant_id == tenant.id, Policy.name == name)
                    .order_by(PolicyVersion.version.desc()).limit(1))
                if v is None:
                    return None
                latest[name] = v
            r = Redis.from_url(settings.redis_url)
            await r.ping()
            await r.aclose()
            return {"tenant": str(tenant.id), "original": tenant.active_policy_version_id,
                    **latest}
    except Exception:
        return None
    finally:
        await engine.dispose()


SETUP = asyncio.run(_setup())
pytestmark = pytest.mark.skipif(SETUP is None, reason="需要已 seed 的 PostgreSQL 與 Redis")


def make_engine(redis_url: str | None = None) -> tuple[PolicyEngine, Redis]:
    redis = Redis.from_url(redis_url or settings.redis_url)
    return PolicyEngine(redis, async_session_factory, discover_guard_classes()), redis


async def test_get_active_reads_db_and_caches() -> None:
    assert SETUP is not None
    await engine.dispose()
    pe, redis = make_engine()
    try:
        await pe.invalidate(SETUP["tenant"])
        snap = await pe.get_active(SETUP["tenant"])
        assert snap.id == SETUP["original"] and snap.guards
        assert await redis.get(cache_key(SETUP["tenant"])) is not None
        assert (await pe.get_active(SETUP["tenant"])) == snap  # 第二次由快取取得
    finally:
        await redis.aclose()
        await engine.dispose()


async def test_e12_activate_takes_effect_within_2s() -> None:
    assert SETUP is not None
    await engine.dispose()
    pe, redis = make_engine()
    sub = redis.pubsub()
    await sub.subscribe(POLICY_CHANNEL)
    try:
        before = await pe.get_active(SETUP["tenant"])
        t0 = time.perf_counter()
        await pe.activate(SETUP["tenant"], SETUP["strict"])
        after = await pe.get_active(SETUP["tenant"])
        elapsed = time.perf_counter() - t0
        assert after.id == SETUP["strict"] and after.name == "strict" and after != before
        assert elapsed < 2.0
        msgs = [await sub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                for _ in range(2)]
        assert any(m and m["data"].decode() == SETUP["tenant"] for m in msgs)
    finally:
        await pe.activate(SETUP["tenant"], SETUP["original"])
        await sub.aclose()  # type: ignore[no-untyped-call]
        await redis.aclose()
        await engine.dispose()


async def test_activate_rejects_foreign_version() -> None:
    assert SETUP is not None
    await engine.dispose()
    pe, redis = make_engine()
    try:
        with pytest.raises(ValueError, match="找不到"):
            await pe.activate(SETUP["tenant"], uuid.uuid4())
    finally:
        await redis.aclose()
        await engine.dispose()


async def test_redis_down_falls_back_to_db() -> None:
    assert SETUP is not None
    await engine.dispose()
    pe, redis = make_engine("redis://127.0.0.1:1/0")
    try:
        snap = await pe.get_active(SETUP["tenant"])
        assert snap.id == SETUP["original"]
    finally:
        await redis.aclose()
        await engine.dispose()


async def test_unknown_tenant_gets_balanced_default() -> None:
    await engine.dispose()
    pe, redis = make_engine()
    try:
        snap = await pe.get_active(str(uuid.uuid4()))
        assert snap.name == "balanced" and snap.id is None
    finally:
        await pe.invalidate("x")
        await redis.aclose()
        await engine.dispose()
