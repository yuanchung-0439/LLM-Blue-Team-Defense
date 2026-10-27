"""熱更新訂閱整合測試（需要本機 Redis；E7 另需已 seed 的 PostgreSQL）。

E7：新增機密詞後發布 `dict:updated`，2 秒內不重啟即生效。
"""

import asyncio
import time
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import settings
from app.db.session import async_session_factory, engine
from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.guards.dlp.keyword import KeywordGuard
from app.pipeline.context import GuardContext
from app.services.pubsub import (
    DICT_CHANNEL,
    POLICY_CHANNEL,
    RULES_CHANNEL,
    ReloadSubscriber,
    guard_reloaders,
    publish,
)

DEMO_TERM = "天狼星計畫"


async def _redis_up() -> bool:
    client = Redis.from_url(settings.redis_url)
    try:
        return bool(await client.ping())
    except Exception:
        return False
    finally:
        await client.aclose()


REDIS_UP = asyncio.run(_redis_up())
needs_redis = pytest.mark.skipif(not REDIS_UP, reason="需要本機 Redis")


def ctx(text_: str, tenant_id: str = "t") -> GuardContext:
    return GuardContext(request_id="req_hot", tenant_id=tenant_id, user_id="u",
                        messages=[], original_text=text_)


async def wait_until(predicate: Any, timeout: float = 2.0) -> float:  # noqa: ASYNC109
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if await predicate():
            return time.perf_counter() - t0
        await asyncio.sleep(0.05)
    raise AssertionError(f"{timeout} 秒內未生效")


# ---------- guard_reloaders ----------

def test_guard_reloaders_maps_channels_to_loaded_guards() -> None:
    class Rules(BaseGuard):
        name = "input.injection_rules"
        stage = Stage.INPUT

        async def reload(self) -> None: ...

        async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
            raise NotImplementedError

    keyword, rules = KeywordGuard(entries=[]), Rules()
    m = guard_reloaders({Stage.DLP: [keyword], Stage.INPUT: [rules]})
    assert m[DICT_CHANNEL] == [keyword.load]
    assert m[RULES_CHANNEL] == [rules.reload]
    assert m[POLICY_CHANNEL] == []
    assert guard_reloaders({}) == {DICT_CHANNEL: [], RULES_CHANNEL: [], POLICY_CHANNEL: []}


async def test_publish_rejects_unknown_channel() -> None:
    with pytest.raises(ValueError):
        await publish("unknown:channel")


# ---------- 訂閱行為（真 Redis） ----------

@needs_redis
async def test_subscriber_dispatches_and_isolates_failures() -> None:
    calls: list[str] = []

    async def ok() -> None:
        calls.append("ok")

    async def broken() -> None:
        raise RuntimeError("reload failed")

    sub = ReloadSubscriber({RULES_CHANNEL: [broken, ok], DICT_CHANNEL: []})
    sub.start()
    try:
        await asyncio.wait_for(sub.ready.wait(), 5)
        assert await publish(RULES_CHANNEL) >= 1
        await wait_until(lambda: _true(calls == ["ok"]))
        assert sub.reloads == 1  # broken 失敗不影響 ok
    finally:
        await sub.stop()


async def _true(value: bool) -> bool:
    return value


@needs_redis
async def test_subscriber_reconnects_after_redis_error() -> None:
    sub = ReloadSubscriber({RULES_CHANNEL: [_noop]}, redis_url="redis://127.0.0.1:1/0",
                           retry_delay=0.05)
    sub.start()
    await asyncio.sleep(0.3)  # 連不上時不丟例外、持續重試
    assert not sub.ready.is_set()
    await sub.stop()


async def _noop() -> None:
    return None


# ---------- E7：機密詞即時生效 ----------

async def _default_tenant_id() -> str:
    async with async_session_factory() as s:
        return str(await s.scalar(text("select id from tenants where name = 'default'")))


async def _confidential_dictionary_id() -> Any:
    async with async_session_factory() as s:
        return await s.scalar(
            text("select id from keyword_dictionaries where name = 'confidential'")
        )


async def _db_ready() -> bool:
    try:
        return await _confidential_dictionary_id() is not None
    except Exception:
        return False
    finally:
        await engine.dispose()


DB_READY = REDIS_UP and asyncio.run(_db_ready())


@pytest.mark.skipif(not DB_READY, reason="需要已 seed 的 PostgreSQL 與 Redis")
async def test_e7_new_keyword_takes_effect_within_2s() -> None:
    await engine.dispose()  # 丟棄其他測試在已關閉 event loop 建立的連線
    guard = KeywordGuard()
    await guard.load()
    tenant = await _default_tenant_id()  # 詞庫依 tenant 隔離
    assert (await guard.check(ctx(f"{DEMO_TERM}進度？", tenant), {})).action is Action.ALLOW

    sub = ReloadSubscriber(guard_reloaders({Stage.DLP: [guard]}))
    sub.start()
    dictionary_id = await _confidential_dictionary_id()
    try:
        await asyncio.wait_for(sub.ready.wait(), 5)
        async with async_session_factory() as s, s.begin():
            await s.execute(
                text("insert into keywords (dictionary_id, term, severity, action) "
                     "values (:d, :t, 4, 'block')"),
                {"d": dictionary_id, "t": DEMO_TERM},
            )
        t0 = time.perf_counter()
        await publish(DICT_CHANNEL)

        async def blocked() -> bool:
            res = await guard.check(ctx(f"{DEMO_TERM}進度？", tenant), {})
            return res.action is Action.BLOCK

        await wait_until(blocked, timeout=2.0)
        print(f"E7 生效時間 {time.perf_counter() - t0:.2f}s")
    finally:
        await sub.stop()
        async with async_session_factory() as s, s.begin():  # Demo 前「天狼星計畫」不可留在詞庫
            await s.execute(text("delete from keywords where term = :t"), {"t": DEMO_TERM})
        await engine.dispose()
