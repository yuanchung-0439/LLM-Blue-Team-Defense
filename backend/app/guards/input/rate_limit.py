"""以 Redis 固定視窗限制每分鐘請求與每日 token 用量。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as redis
from pydantic import Field
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext

__all__ = ["RateLimitConfig", "RateLimitGuard"]

logger = logging.getLogger(__name__)
MINUTE_TTL_SECONDS = 60
DAILY_TTL_SECONDS = 2 * 24 * 60 * 60


class RateLimitConfig(GuardConfig):
    """固定視窗限流設定。"""

    requests_per_minute: int = Field(default=60, gt=0)
    daily_token_budget: int | None = Field(default=None, gt=0)


class RateLimitGuard(BaseGuard):
    name = "input.rate_limit"
    stage = Stage.INPUT
    ConfigModel = RateLimitConfig

    def __init__(
        self,
        redis_client: Redis | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._redis = redis_client or redis.from_url(  # type: ignore[no-untyped-call]
            settings.redis_url, decode_responses=True
        )
        self._clock = clock or (lambda: datetime.now(UTC))

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = self.parse_config(cfg)
        assert isinstance(config, RateLimitConfig)
        now = self._clock()
        identity = f"{ctx.tenant_id}:{ctx.user_id}"

        try:
            minute = int(now.timestamp() // MINUTE_TTL_SECONDS)
            request_count = await self._increment(
                f"rl:{identity}:{minute}", 1, MINUTE_TTL_SECONDS
            )
            if request_count > config.requests_per_minute:
                retry_after = MINUTE_TTL_SECONDS - int(now.timestamp()) % MINUTE_TTL_SECONDS
                return self.result(
                    Action.BLOCK,
                    reasons=[
                        "requests_per_minute:"
                        f"{request_count}>{config.requests_per_minute}"
                    ],
                    findings=[
                        {
                            "type": "rate_limit",
                            "limit": config.requests_per_minute,
                            "actual": request_count,
                            "retry_after": retry_after,
                        }
                    ],
                )

            token_count = _usage_tokens(ctx)
            if config.daily_token_budget is not None and token_count > 0:
                day = now.astimezone(UTC).date().isoformat()
                daily_count = await self._increment(
                    f"tok:{identity}:{day}", token_count, DAILY_TTL_SECONDS
                )
                if daily_count > config.daily_token_budget:
                    return self.result(
                        Action.BLOCK,
                        reasons=[f"daily_tokens:{daily_count}>{config.daily_token_budget}"],
                        findings=[
                            {
                                "type": "daily_token_budget",
                                "limit": config.daily_token_budget,
                                "actual": daily_count,
                            }
                        ],
                    )
        except (RedisError, OSError):
            logger.warning("Redis 限流不可用，已 fail-open", exc_info=True)
            return self.result(Action.ALLOW, reasons=["rate_limit_unavailable"])

        return self.result(Action.ALLOW)

    async def _increment(self, key: str, amount: int, ttl: int) -> int:
        if amount == 1:
            count = int(await self._redis.incr(key))
        else:
            count = int(await self._redis.incrby(key, amount))
        if count == amount:
            await self._redis.expire(key, ttl)
        return count


def _usage_tokens(ctx: GuardContext) -> int:
    """讀取 LiteLLM usage；輸入階段尚無 usage 時不預先猜測 token。"""
    if ctx.usage is None:
        return 0
    total = ctx.usage.get("total_tokens", 0)
    return total if isinstance(total, int) and total > 0 else 0
