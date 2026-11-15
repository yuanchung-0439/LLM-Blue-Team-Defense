"""詞庫 / 規則 / 策略的熱更新。

Admin API 修改資料後呼叫 `publish(CHANNEL)`；每個 worker 的 `ReloadSubscriber` 收到訊息就重新載入
對應的 Guard，不需重啟。Guard 的載入方法都先在區域變數建好資料再一次替換，所以進行中的請求不會
看到半成品。worker 啟動時本來就會從 DB 完整載入（registry），訂閱只負責之後的變更。

Redis 斷線時訂閱迴圈會退避重連，不影響服務；斷線期間的變更會在重連後由下一次通知或重啟補上。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from app.core.config import settings
from app.guards.base import BaseGuard, Stage

__all__ = [
    "CHANNELS",
    "DICT_CHANNEL",
    "POLICY_CHANNEL",
    "RULES_CHANNEL",
    "ReloadSubscriber",
    "guard_reloaders",
    "publish",
]

logger = logging.getLogger(__name__)

DICT_CHANNEL = "dict:updated"
RULES_CHANNEL = "rules:updated"
POLICY_CHANNEL = "policy:updated"
CHANNELS = (DICT_CHANNEL, RULES_CHANNEL, POLICY_CHANNEL)

Reloader = Callable[[], Awaitable[None]]
GuardMap = Mapping[Stage, Sequence[BaseGuard]]

# 頻道 → 需要重新載入的 Guard 名稱與方法名
_RELOAD_TARGETS: dict[str, tuple[tuple[str, str], ...]] = {
    DICT_CHANNEL: (("dlp.keyword", "load"), ("output.keyword", "load")),
    RULES_CHANNEL: (("input.injection_rules", "reload"),),
    POLICY_CHANNEL: (),  # 策略快取由策略引擎訂閱
}


def guard_reloaders(guards: GuardMap) -> dict[str, list[Reloader]]:
    """依 `_RELOAD_TARGETS` 從已載入的 Guard 找出各頻道要呼叫的 reload 函式。"""
    by_name = {g.name: g for group in guards.values() for g in group}
    result: dict[str, list[Reloader]] = {}
    for channel, targets in _RELOAD_TARGETS.items():
        fns: list[Reloader] = []
        for name, method in targets:
            guard = by_name.get(name)
            fn = getattr(guard, method, None) if guard is not None else None
            if callable(fn):
                fns.append(fn)
        result[channel] = fns
    return result


async def publish(channel: str, message: str = "1", *, redis: Redis | None = None) -> int:
    """發布更新通知，回傳收到的訂閱者數量。"""
    if channel not in CHANNELS:
        raise ValueError(f"未知頻道：{channel}")
    client = redis or Redis.from_url(settings.redis_url)
    try:
        return int(await client.publish(channel, message))
    finally:
        if redis is None:
            await client.aclose()


class ReloadSubscriber:
    """背景訂閱 Redis 頻道，收到訊息後依序呼叫對應的 reload 函式。"""

    def __init__(
        self,
        handlers: Mapping[str, Iterable[Reloader]],
        *,
        redis_url: str | None = None,
        retry_delay: float = 1.0,
        max_retry_delay: float = 30.0,
    ) -> None:
        self._handlers = {ch: list(fns) for ch, fns in handlers.items()}
        self._redis_url = redis_url or settings.redis_url
        self._retry_delay = retry_delay
        self._max_retry_delay = max_retry_delay
        self._task: asyncio.Task[None] | None = None
        self.ready = asyncio.Event()
        """完成訂閱後設定；測試可等待它再發布。"""
        self.reloads = 0

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="reload-subscriber")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        delay = self._retry_delay
        channels = [ch for ch, fns in self._handlers.items() if fns]
        if not channels:
            return
        while True:
            try:
                await self._listen(channels)
                delay = self._retry_delay
            except asyncio.CancelledError:
                raise
            except Exception:
                self.ready.clear()
                logger.warning("熱更新訂閱中斷，%.0f 秒後重連", delay, exc_info=True)
                await asyncio.sleep(delay)
                delay = min(delay * 2, self._max_retry_delay)

    async def _listen(self, channels: list[str]) -> None:
        client = Redis.from_url(self._redis_url)
        pubsub = client.pubsub()
        try:
            await pubsub.subscribe(*channels)
            self.ready.set()
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                await self._dispatch(_decode(message.get("channel")))
        finally:
            await pubsub.aclose()
            await client.aclose()

    async def _dispatch(self, channel: str) -> None:
        for fn in self._handlers.get(channel, ()):
            try:
                await fn()
                self.reloads += 1
            except Exception:  # 單一 Guard 重載失敗時沿用舊資料，不影響其他 Guard
                logger.exception("頻道 %s 的重新載入失敗，沿用舊資料", channel)


def _decode(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def review_channel(tenant_id: UUID, task_id: UUID | None = None) -> str:
    tenant_channel = f"reviews:{tenant_id}"
    return f"{tenant_channel}:{task_id}" if task_id is not None else tenant_channel


async def publish_review(tenant_id: UUID, task_id: UUID, message: str) -> None:
    """通知租戶管理端與該任務的使用端。"""
    try:
        async with Redis.from_url(settings.redis_url, socket_timeout=2) as client:
            async with client.pipeline(transaction=False) as pipe:
                pipe.publish(review_channel(tenant_id), message)
                pipe.publish(review_channel(tenant_id, task_id), message)
                await pipe.execute()
    except Exception:
        logger.warning("人工審查事件發布失敗：%s", task_id, exc_info=True)
