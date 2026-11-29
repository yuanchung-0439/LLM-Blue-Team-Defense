"""Session 風險累積與自動升級（docs/12 §Runtime「Session 風險累積」）。

- 每次請求結束由 Gateway 呼叫 `record()`：決策為 BLOCK（不含限流）就記入 Redis sorted set
  `risk:{tenant}:{user}`（時間戳），只看最近 `window` 秒。
- 視窗內被擋 ≥ `threshold` 次 → `users.risk_level = 'elevated'`、Redis `risk:level:{tenant}:{user}`
  標記 1 小時，並發布 `events:new`（前端 Toast / 儀表板「已自動升級防禦」）。
- Gateway 選策略時呼叫 `policy_for()`：已升級的使用者改用該 tenant 的 strict 策略最新版本。
- 不做成 BaseGuard：輸入層被擋時（fail_fast）不會執行 Runtime 層，攻擊恰好多半在輸入層被擋。
- Redis / DB 故障一律放行（只記 warning），不影響正常請求。
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.alerts import schedule_alert
from app.db.models import Policy, PolicyVersion, User
from app.guards.base import Action, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.policy.defaults import get_default
from app.policy.models import PolicySnapshot

__all__ = ["ELEVATED", "RiskTracker"]

logger = logging.getLogger(__name__)
ELEVATED = "elevated"
EVENTS_CHANNEL = "events:new"
_NOT_COUNTED = frozenset({"input.rate_limit"})  # 限流不是攻擊訊號
LEVEL_TTL_SECONDS = 3600


class RiskTracker:
    def __init__(
        self,
        redis: Redis,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        threshold: int = 5,
        window: int = 600,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._redis = redis
        self._sessions = session_factory
        self.threshold = threshold
        self.window = window
        self._clock = clock

    @staticmethod
    def _counter_key(tenant_id: str, user_id: str) -> str:
        return f"risk:{tenant_id}:{user_id}"

    @staticmethod
    def _level_key(tenant_id: str, user_id: str) -> str:
        return f"risk:level:{tenant_id}:{user_id}"

    async def record(self, ctx: GuardContext) -> bool:
        """記錄本次請求；回傳是否因本次而升級。"""
        blocked = [r for r in ctx.results
                   if r.action is Action.BLOCK and r.guard not in _NOT_COUNTED]
        if not blocked:
            return False
        try:
            return await self._record_block(ctx)
        except Exception:
            logger.warning("風險累積記錄失敗：%s", ctx.request_id, exc_info=True)
            return False

    async def _record_block(self, ctx: GuardContext) -> bool:
        key = self._counter_key(ctx.tenant_id, ctx.user_id)
        now = self._clock()
        await self._redis.zadd(key, {f"{ctx.request_id}:{uuid.uuid4().hex[:6]}": now})
        await self._redis.zremrangebyscore(key, 0, now - self.window)
        await self._redis.expire(key, LEVEL_TTL_SECONDS)
        count = int(await self._redis.zcard(key))
        if count < self.threshold:
            return False
        level_key = self._level_key(ctx.tenant_id, ctx.user_id)
        if not await self._redis.set(level_key, ELEVATED, ex=LEVEL_TTL_SECONDS, nx=True):
            return False  # 已經升級過
        await self._set_user_level(ctx.user_id, ELEVATED)
        result = GuardResult(
            guard="runtime.risk", stage=Stage.RUNTIME, action=Action.FLAG,
            reasons=["risk_elevated"],
        )
        severity = "high"
        payload = {
            "request_id": ctx.request_id, "tenant_id": ctx.tenant_id, "user_id": ctx.user_id,
            "decision": result.action.value, "stage": result.stage.value, "guard": result.guard,
            "category": result.reasons[0], "severity": severity, "blocked_count": count,
        }
        try:
            await self._redis.publish(EVENTS_CHANNEL, json.dumps(payload, ensure_ascii=False))
        finally:
            schedule_alert(ctx.tenant_id, ctx.request_id, severity, result)
        logger.warning("使用者 %s 在 %d 秒內被擋 %d 次，已自動升級為 strict",
                       ctx.user_id, self.window, count)
        return True

    async def is_elevated(self, tenant_id: str, user_id: str) -> bool:
        try:
            if await self._redis.get(self._level_key(tenant_id, user_id)):
                return True
            uid = _uuid(user_id)
            if uid is None:
                return False
            async with self._sessions() as session:
                level = await session.scalar(select(User.risk_level).where(User.id == uid))
            return level == ELEVATED
        except Exception:
            logger.warning("讀取風險等級失敗，視為 normal", exc_info=True)
            return False

    async def policy_for(
        self, tenant_id: str, user_id: str,
        active: Callable[[], Awaitable[PolicySnapshot]],
    ) -> PolicySnapshot:
        """一般使用者回傳 tenant 啟用策略；已升級者回傳 tenant 的 strict 最新版本。"""
        if not await self.is_elevated(tenant_id, user_id):
            return await active()
        return await self._strict(tenant_id)

    async def reset(self, tenant_id: str, user_id: str) -> None:
        """解除升級（管理員 / 測試 / Demo reset 用）。"""
        await self._redis.delete(self._counter_key(tenant_id, user_id),
                                 self._level_key(tenant_id, user_id))
        await self._set_user_level(user_id, "normal")

    async def reset_tenant(self, tenant_id: str) -> int:
        """清除 tenant 全部使用者的 Redis 風險鍵（Demo reset；DB 由呼叫端重設）。"""
        keys: list[Any] = []
        for pattern in (f"risk:{tenant_id}:*", f"risk:level:{tenant_id}:*"):
            keys += [k async for k in self._redis.scan_iter(match=pattern)]
        if keys:
            await self._redis.delete(*keys)
        return len(keys)

    async def _strict(self, tenant_id: str) -> PolicySnapshot:
        tid = _uuid(tenant_id)
        try:
            if tid is not None:
                async with self._sessions() as session:
                    found = (await session.execute(
                        select(PolicyVersion, Policy.name)
                        .join(Policy, Policy.id == PolicyVersion.policy_id)
                        .where(Policy.tenant_id == tid, Policy.name == "strict")
                        .order_by(PolicyVersion.version.desc()).limit(1)
                    )).first()
                if found is not None:
                    version, name = found
                    data = dict(version.config or {})
                    data.update(id=version.id, name=name, version=version.version)
                    return PolicySnapshot.model_validate(data)
        except Exception:
            logger.warning("讀取 strict 策略失敗，使用預設 strict", exc_info=True)
        return get_default("strict")

    async def _set_user_level(self, user_id: str, level: str) -> None:
        uid = _uuid(user_id)
        if uid is None:  # API Key 沒綁使用者時只靠 Redis 標記
            return
        async with self._sessions() as session, session.begin():
            await session.execute(update(User).where(User.id == uid).values(risk_level=level))


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None

