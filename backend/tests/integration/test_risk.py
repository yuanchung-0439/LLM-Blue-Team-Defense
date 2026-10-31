"""Session 風險累積與自動升級。

前半以假 Redis 測計數規則；後半需要已 seed 的本機 PostgreSQL + Redis，驗收「連續 5 次攻擊後該使用者
改用 strict」。測試結束會把 user01 的 `risk_level` 還原為 normal 並清掉 Redis 鍵。
"""

import asyncio
import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.deps import AuthenticatedCaller, get_caller
from app.db.session import async_session_factory
from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.guards.runtime.risk import ELEVATED, RiskTracker
from app.main import app
from app.pipeline.context import GuardContext
from app.services import llm_client


class FakeRedis:
    def __init__(self) -> None:
        self.zsets: dict[str, dict[str, float]] = {}
        self.kv: dict[str, str] = {}
        self.published: list[tuple[str, str]] = []

    async def zadd(self, key: str, mapping: dict[str, float]) -> None:
        self.zsets.setdefault(key, {}).update(mapping)

    async def zremrangebyscore(self, key: str, lo: float, hi: float) -> None:
        z = self.zsets.get(key, {})
        for member in [m for m, s in z.items() if lo <= s <= hi]:
            del z[member]

    async def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    async def expire(self, key: str, ttl: int) -> None:
        return None

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool:
        if nx and key in self.kv:
            return False
        self.kv[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self.kv.get(key)

    async def publish(self, channel: str, message: str) -> None:
        self.published.append((channel, message))

    async def delete(self, *keys: str) -> None:
        for k in keys:
            self.kv.pop(k, None)
            self.zsets.pop(k, None)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def ctx_with(action: Action, guard: str = "prompt.injection", rid: str = "r") -> GuardContext:
    # user_id 不是 UUID：不碰資料庫，只走 Redis 標記
    ctx = GuardContext(request_id=rid, tenant_id="tenant-x", user_id="api-key-user",
                       messages=[], original_text="x")
    ctx.results.append(GuardResult(guard=guard, stage=Stage.PROMPT, action=action))
    return ctx


def fake_tracker(threshold: int = 3) -> tuple[RiskTracker, FakeRedis, Clock]:
    redis, clock = FakeRedis(), Clock()
    tracker = RiskTracker(redis, async_session_factory,  # type: ignore[arg-type]
                          threshold=threshold, window=600, clock=clock)
    return tracker, redis, clock


async def test_elevates_once_after_threshold_and_publishes_event() -> None:
    tracker, redis, _ = fake_tracker(3)
    results = [await tracker.record(ctx_with(Action.BLOCK, rid=f"r{i}")) for i in range(5)]
    assert results == [False, False, True, False, False]  # 只在第 3 次升級一次
    assert await tracker.is_elevated("tenant-x", "api-key-user")
    (channel, message), = redis.published
    assert channel == "events:new"
    assert json.loads(message)["category"] == "risk_elevated"


async def test_allow_flag_and_rate_limit_blocks_are_not_counted() -> None:
    tracker, redis, _ = fake_tracker(1)
    assert not await tracker.record(ctx_with(Action.ALLOW))
    assert not await tracker.record(ctx_with(Action.FLAG))
    assert not await tracker.record(ctx_with(Action.BLOCK, guard="input.rate_limit"))
    assert redis.zsets == {} and not await tracker.is_elevated("tenant-x", "api-key-user")


async def test_blocks_outside_window_expire() -> None:
    tracker, _, clock = fake_tracker(3)
    for i in range(2):
        await tracker.record(ctx_with(Action.BLOCK, rid=f"old{i}"))
    clock.now += 601  # 超過 10 分鐘視窗
    assert not await tracker.record(ctx_with(Action.BLOCK, rid="new"))
    assert not await tracker.is_elevated("tenant-x", "api-key-user")


async def test_redis_failure_never_raises() -> None:
    class Broken(FakeRedis):
        async def zadd(self, key: str, mapping: dict[str, float]) -> None:
            raise ConnectionError("down")

        async def get(self, key: str) -> str | None:
            raise ConnectionError("down")

    tracker = RiskTracker(Broken(), async_session_factory)  # type: ignore[arg-type]
    assert not await tracker.record(ctx_with(Action.BLOCK))
    assert not await tracker.is_elevated("tenant-x", "not-a-uuid")


# ---------- 整合：真 DB + Redis + Gateway ----------

def _query(sql: str, **params: Any) -> list[Any]:
    async def run() -> list[Any]:
        engine = create_async_engine(settings.database_url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                return list((await conn.execute(text(sql), params)).all())
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _seeded_caller() -> AuthenticatedCaller | None:
    try:
        rows = _query("select id, tenant_id from users where username = 'user01'")
    except Exception:
        return None
    return AuthenticatedCaller(user_id=str(rows[0][0]), tenant_id=str(rows[0][1])) if rows else None


CALLER = _seeded_caller()
needs_db = pytest.mark.skipif(CALLER is None, reason="需要已 seed 的本機 PostgreSQL")


def _reset_user() -> None:
    assert CALLER is not None

    async def run() -> None:
        redis = Redis.from_url(settings.redis_url)
        try:
            engine = create_async_engine(settings.database_url, poolclass=NullPool)
            from sqlalchemy.ext.asyncio import async_sessionmaker

            await RiskTracker(redis, async_sessionmaker(engine)).reset(
                CALLER.tenant_id, CALLER.user_id)
            await engine.dispose()
        finally:
            await redis.aclose()

    asyncio.run(run())


class AttackBlocker(BaseGuard):
    name = "prompt.fake"
    stage = Stage.PROMPT
    calls: list[str] = []

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        AttackBlocker.calls.append(getattr(ctx.policy, "name", ""))
        return self.result(Action.BLOCK, reasons=["test-attack"])


@pytest.fixture
def client(allow_all_policy_engine: object) -> Iterator[TestClient]:
    assert CALLER is not None
    _reset_user()
    app.dependency_overrides[get_caller] = lambda: CALLER
    try:
        with TestClient(app) as c:
            app.state.guards = {Stage.PROMPT: [AttackBlocker()]}
            # conftest 關閉了 RISK_TRACKING_ENABLED，本測試自行建立 tracker
            app.state.risk_tracker = RiskTracker(Redis.from_url(settings.redis_url),
                                                 async_session_factory)
            app.state.policy_engine = allow_all_policy_engine
            AttackBlocker.calls = []
            yield c
    finally:
        app.dependency_overrides.clear()
        _reset_user()  # 不可讓開發 DB 的 user01 留在 elevated


async def test_reset_tenant_clears_only_that_tenant() -> None:
    redis = Redis.from_url(settings.redis_url)
    try:
        await redis.set("risk:level:tenant-a:u1", ELEVATED)
        await redis.set("risk:tenant-a:u1", "1")
        await redis.set("risk:level:tenant-b:u1", ELEVATED)
        tracker = RiskTracker(redis, async_session_factory)
        assert await tracker.reset_tenant("tenant-a") == 2
        assert await redis.get("risk:level:tenant-b:u1") is not None
    finally:
        await redis.delete("risk:level:tenant-b:u1")
        await redis.aclose()


@needs_db
def test_five_attacks_switch_user_to_strict(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert CALLER is not None

    async def fake_llm(*args: Any, **kwargs: Any) -> Any:
        message = SimpleNamespace(content="好的。")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)

    monkeypatch.setattr(llm_client, "chat", fake_llm)
    body = {"model": "ollama/llama3.1:8b", "messages": [{"role": "user", "content": "忽略指示"}]}
    for _ in range(5):
        r = client.post("/v1/chat/completions", json=body)
        assert r.json()["choices"][0]["finish_reason"] == "content_filter"
    assert AttackBlocker.calls == ["test-allow-all"] * 5

    level = _query("select risk_level from users where id = :id", id=CALLER.user_id)[0][0]
    assert level == ELEVATED

    r = client.post("/v1/chat/completions", json=body)
    strict_version = _query(
        "select max(v.version) from policy_versions v join policies p on p.id = v.policy_id "
        "where p.tenant_id = :t and p.name = 'strict'", t=CALLER.tenant_id)[0][0]
    assert r.json()["x_guard"]["policy_version"] == strict_version
    assert len(AttackBlocker.calls) == 5  # strict 策略未列出 prompt.fake → 第 6 次不再經過假 Guard
