"""執行期 token 預算 Guard。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as redis
from pydantic import Field
from redis.asyncio import Redis

from app.core.config import settings
from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext

__all__ = ["RuntimeMetricsConfig", "RuntimeMetricsGuard"]

DAILY_TTL_SECONDS = 2 * 24 * 60 * 60


class RuntimeMetricsConfig(GuardConfig):
    """執行期用量限制；None 表示不限制每日 token。"""

    daily_token_budget: int | None = Field(default=None, ge=0)


class RuntimeMetricsGuard(BaseGuard):
    """累計已完成呼叫的 token，超出每日預算時阻擋。"""

    name = "runtime.metrics"
    stage = Stage.RUNTIME
    ConfigModel = RuntimeMetricsConfig

    def __init__(
        self,
        redis_client: Redis | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._redis = redis_client or redis.from_url(  # type: ignore[no-untyped-call]
            settings.redis_url,
            decode_responses=True,
        )
        self._clock = clock or (lambda: datetime.now(UTC))

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        config = self.parse_config(cfg)
        assert isinstance(config, RuntimeMetricsConfig)
        tokens = _usage_tokens(ctx)
        if config.daily_token_budget is None or tokens == 0:
            return self.result(Action.ALLOW)

        day = self._clock().astimezone(UTC).date().isoformat()
        key = f"runtime:tokens:{ctx.tenant_id}:{ctx.user_id}:{day}"
        total = int(await self._redis.incrby(key, tokens))
        if total == tokens:
            await self._redis.expire(key, DAILY_TTL_SECONDS)
        if total <= config.daily_token_budget:
            return self.result(Action.ALLOW)
        return self.result(
            Action.BLOCK,
            reasons=[f"daily_tokens:{total}>{config.daily_token_budget}"],
            findings=[
                {
                    "type": "daily_token_budget",
                    "limit": config.daily_token_budget,
                    "actual": total,
                }
            ],
        )


def _usage_tokens(ctx: GuardContext) -> int:
    if ctx.usage is None:
        return 0
    value = ctx.usage.get("total_tokens")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    prompt = ctx.usage.get("prompt_tokens")
    completion = ctx.usage.get("completion_tokens")
    return sum(
        value
        for value in (prompt, completion)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0
    )
