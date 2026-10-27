"""策略引擎：Redis 快取、啟用新版本、熱更新。規格見 docs/01 ADR-7。

- `get_active(tenant_id)`：先讀 Redis `policy:{tenant_id}`，未命中再讀 DB 的
  `tenants.active_policy_version_id`
  並回寫快取。快取只存在 Redis（所有 worker 共用、無程序內快取），因此 `activate()` 刪除快取後，
  下一個請求就會拿到新版本（E12）。
- 每個請求在開頭取得一次快照並放進 `GuardContext.policy`，整個請求都用同一版本（版本凍結）。
- Redis 故障時直接讀 DB；DB 也沒有啟用版本時退回 `balanced` 預設策略並記錄 warning。
- `activate()` 會先以各 Guard 的 ConfigModel 嚴格驗證，再更新、刪快取、發布 `policy:updated`。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Policy, PolicyVersion, Tenant
from app.guards.base import BaseGuard
from app.policy.defaults import get_default
from app.policy.models import PolicySnapshot, PolicyValidationError, validate_guard_configs
from app.services.pubsub import POLICY_CHANNEL

__all__ = ["CACHE_TTL_SECONDS", "PolicyEngine", "cache_key"]

logger = logging.getLogger(__name__)
CACHE_TTL_SECONDS = 600


def cache_key(tenant_id: str) -> str:
    return f"policy:{tenant_id}"


class PolicyEngine:
    def __init__(
        self,
        redis: Redis,
        session_factory: async_sessionmaker[AsyncSession],
        guard_classes: Iterable[type[BaseGuard]] = (),
        *,
        ttl: int = CACHE_TTL_SECONDS,
    ) -> None:
        self._redis = redis
        self._sessions = session_factory
        self._guard_classes = tuple(guard_classes)
        self._ttl = ttl

    async def get_active(self, tenant_id: str) -> PolicySnapshot:
        try:
            raw = await self._redis.get(cache_key(tenant_id))
        except Exception:
            logger.warning("讀取策略快取失敗，改讀資料庫", exc_info=True)
            raw = None
        if raw is not None:
            return PolicySnapshot.model_validate_json(raw)

        snapshot = await self._load_from_db(tenant_id)
        try:
            await self._redis.set(cache_key(tenant_id), snapshot.model_dump_json(), ex=self._ttl)
        except Exception:
            logger.warning("寫入策略快取失敗", exc_info=True)
        return snapshot

    async def activate(self, tenant_id: str, version_id: UUID) -> PolicySnapshot:
        """啟用指定版本；版本不屬於該 tenant 或內容驗證失敗時丟 ValueError。"""
        async with self._sessions() as session, session.begin():
            row = await session.execute(
                select(PolicyVersion, Policy)
                .join(Policy, PolicyVersion.policy_id == Policy.id)
                .where(PolicyVersion.id == version_id, Policy.tenant_id == UUID(tenant_id))
            )
            found = row.first()
            if found is None:
                raise ValueError("找不到此 tenant 的策略版本")
            version, policy = found
            snapshot = _snapshot(version, policy.name)
            if self._guard_classes:
                validate_guard_configs(snapshot, self._guard_classes, strict=True)
            tenant = await session.get(Tenant, UUID(tenant_id))
            if tenant is None:
                raise ValueError("找不到 tenant")
            tenant.active_policy_version_id = version.id
        await self.invalidate(tenant_id)
        try:
            await self._redis.publish(POLICY_CHANNEL, tenant_id)
        except Exception:
            logger.warning("發布 policy:updated 失敗（快取已刪除，仍會生效）", exc_info=True)
        return snapshot

    async def invalidate(self, tenant_id: str) -> None:
        try:
            await self._redis.delete(cache_key(tenant_id))
        except Exception:
            logger.warning("刪除策略快取失敗", exc_info=True)

    async def _load_from_db(self, tenant_id: str) -> PolicySnapshot:
        try:
            tenant_uuid = UUID(tenant_id)
        except ValueError:
            return get_default("balanced")
        async with self._sessions() as session:
            row = await session.execute(
                select(PolicyVersion, Policy)
                .join(Policy, PolicyVersion.policy_id == Policy.id)
                .join(Tenant, Tenant.active_policy_version_id == PolicyVersion.id)
                .where(Tenant.id == tenant_uuid)
            )
            found = row.first()
        if found is None:
            logger.warning("tenant %s 沒有啟用中的策略版本，使用 balanced 預設策略", tenant_id)
            return get_default("balanced")
        version, policy = found
        try:
            return _snapshot(version, policy.name)
        except (ValueError, PolicyValidationError):
            logger.exception("策略版本 %s 內容無效，使用 balanced 預設策略", version.id)
            return get_default("balanced")


def _snapshot(version: PolicyVersion, policy_name: str) -> PolicySnapshot:
    data = dict(version.config or {})
    data.update(id=version.id, name=policy_name, version=version.version)
    return PolicySnapshot.model_validate(data)
