"""管理端即時安全事件 SSE。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis

from app.core.config import settings
from app.core.deps import require_role
from app.db.models import User
from app.services.audit import EVENTS_CHANNEL

__all__ = ["router"]

router = APIRouter(prefix="/api/v1/stream", tags=["stream"])
StreamUser = Annotated[User, Depends(require_role("admin", "analyst"))]


@router.get("/events")
def stream_events(current_user: StreamUser) -> StreamingResponse:
    """只推送目前租戶的 BLOCK / FLAG 事件。"""
    return StreamingResponse(
        _event_stream(str(current_user.tenant_id)),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


async def _event_stream(
    tenant_id: str, *, redis: Redis | None = None
) -> AsyncIterator[str]:
    client = redis or Redis.from_url(settings.redis_url)
    pubsub = client.pubsub()
    try:
        await pubsub.subscribe(EVENTS_CHANNEL)
        while True:
            message = await pubsub.get_message(
                ignore_subscribe_messages=True,
                timeout=15.0,
            )
            if message is None:
                yield ": keep-alive\n\n"
                continue
            if message.get("type") != "message":
                continue
            payload = _decode(message.get("data"))
            if _is_visible_event(payload, tenant_id):
                yield f"event: security_event\ndata: {payload}\n\n"
    finally:
        await pubsub.aclose()
        if redis is None:
            await client.aclose()


def _is_visible_event(payload: str, tenant_id: str) -> bool:
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        return False
    return isinstance(data, dict) and data.get("tenant_id") == tenant_id


def _decode(value: Any) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)
