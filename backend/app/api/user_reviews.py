"""使用端審查狀態查詢與完成通知。"""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sse_starlette import EventSourceResponse
from sse_starlette.event import ServerSentEvent

from app.core.config import settings
from app.core.deps import AuthenticatedCaller, Session, get_caller
from app.db.session import async_session_factory
from app.review.service import get_user_review
from app.schemas.review import UserReview
from app.services.pubsub import review_channel

router = APIRouter(prefix="/v1/reviews", tags=["reviews"])
Caller = Annotated[AuthenticatedCaller, Depends(get_caller)]


@router.get("/{task_id}", response_model=UserReview)
async def get_review(task_id: UUID, caller: Caller, session: Session) -> UserReview:
    return await get_user_review(session, caller, task_id)


@router.get("/{task_id}/stream")
async def stream_review(task_id: UUID, caller: Caller, session: Session) -> EventSourceResponse:
    task = await get_user_review(session, caller, task_id)
    await session.rollback()
    return EventSourceResponse(
        _events(task, caller), ping=15,
        ping_message_factory=lambda: ServerSentEvent(comment="保活"),
    )


async def _events(
    initial: UserReview, caller: AuthenticatedCaller,
) -> AsyncIterator[ServerSentEvent]:
    task = initial
    if task.status == "pending":
        try:
            async with Redis.from_url(settings.redis_url, socket_connect_timeout=2) as redis:
                async with redis.pubsub() as subscription:
                    await subscription.subscribe(review_channel(UUID(caller.tenant_id), task.id))
                    while task.status == "pending":
                        # 即使通知遺失，也能在等待逾時後從資料庫取得已提交的決定。
                        task = await _reload(task.id, caller)
                        if task.status == "pending":
                            await subscription.get_message(timeout=5)
        except RedisError:
            while task.status == "pending":
                await asyncio.sleep(5)
                task = await _reload(task.id, caller)

    yield ServerSentEvent(event="review", data=task.model_dump_json())


async def _reload(task_id: UUID, caller: AuthenticatedCaller) -> UserReview:
    async with async_session_factory() as session:
        return await get_user_review(session, caller, task_id)
