"""管理端人工審查佇列、決定與即時事件。"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import case, func, select, tuple_
from sse_starlette import EventSourceResponse
from sse_starlette.event import ServerSentEvent

from app.api.admin.events import GuardResultResponse
from app.api.gateway import active_policy
from app.core.config import settings
from app.core.deps import Session, require_role
from app.db.models import GuardResult, ReviewTask, User
from app.guards.base import Stage
from app.review import service
from app.review.types import RiskLevel
from app.schemas.review import ReviewDecision, ReviewStatus, ReviewTaskResponse
from app.services.pubsub import review_channel

router = APIRouter(prefix="/api/v1/review-tasks", tags=["reviews"])
Reviewer = Annotated[User, Depends(require_role("admin", "analyst"))]
_RISK_ORDER = {"high": 0, "medium": 1, "low": 2}


class ReviewCounts(BaseModel):
    pending: int
    pending_high: int


class ReviewPage(BaseModel):
    items: list[ReviewTaskResponse]
    next_cursor: str | None
    counts: ReviewCounts


class ReviewDetail(ReviewTaskResponse):
    guard_results: list[GuardResultResponse]


@router.get("", response_model=ReviewPage)
async def list_reviews(
    session: Session,
    current_user: Reviewer,
    status: ReviewStatus | Literal[""] | None = None,
    risk_level: RiskLevel | Literal[""] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | Literal[""] | None = None,
) -> ReviewPage:
    tenant = ReviewTask.tenant_id == current_user.tenant_id
    rank = case(_RISK_ORDER, value=ReviewTask.risk_level, else_=3)
    query = service.task_query().where(tenant)
    if status:
        query = query.where(ReviewTask.status == status)
    if risk_level:
        query = query.where(ReviewTask.risk_level == risk_level)
    if cursor:
        item = await session.scalar(select(ReviewTask).where(tenant, ReviewTask.id == cursor))
        if item is None:
            raise HTTPException(status_code=422, detail="無效的分頁游標")
        query = query.where(
            tuple_(rank, ReviewTask.created_at, ReviewTask.id)
            > tuple_(_RISK_ORDER[item.risk_level], item.created_at, item.id),
        )
    rows = (await session.execute(
        query.order_by(rank, ReviewTask.created_at, ReviewTask.id).limit(limit + 1),
    )).all()
    pending, pending_high = (await session.execute(
        select(func.count(), func.count().filter(ReviewTask.risk_level == "high"))
        .where(tenant, ReviewTask.status == "pending"),
    )).one()
    return ReviewPage(
        items=[service.task_response(*row) for row in rows[:limit]],
        next_cursor=str(rows[limit - 1][0].id) if len(rows) > limit else None,
        counts=ReviewCounts(pending=pending, pending_high=pending_high),
    )


@router.get("/stream")
async def stream_reviews(current_user: Reviewer, session: Session) -> EventSourceResponse:
    tenant_id = current_user.tenant_id
    await session.rollback()

    async def events() -> AsyncIterator[ServerSentEvent]:
        try:
            async with asyncio.timeout(service.REVIEW_STREAM_TIMEOUT):
                async with Redis.from_url(settings.redis_url, decode_responses=True) as redis:
                    async with redis.pubsub() as subscription:
                        await subscription.subscribe(review_channel(tenant_id))
                        async for message in subscription.listen():
                            if message["type"] == "message":
                                payload = json.loads(message["data"])
                                yield ServerSentEvent(
                                    event=payload["event"],
                                    data=json.dumps(payload["data"], ensure_ascii=False),
                                )
        except TimeoutError:
            return

    return EventSourceResponse(events(), ping=15)


@router.get("/{task_id}", response_model=ReviewDetail)
async def get_review(task_id: UUID, session: Session, current_user: Reviewer) -> ReviewDetail:
    task = await service.get_task(session, current_user.tenant_id, task_id)
    results = await session.scalars(
        select(GuardResult).where(GuardResult.request_id == task.request_id)
        .order_by(GuardResult.seq),
    )
    return ReviewDetail(
        **task.model_dump(),
        guard_results=[GuardResultResponse.model_validate(row, from_attributes=True)
                       for row in results],
    )


@router.post("/{task_id}/decision", response_model=ReviewTaskResponse)
async def decide_review(
    task_id: UUID, body: ReviewDecision, request: Request, session: Session, current_user: Reviewer,
) -> ReviewTaskResponse:
    guards = getattr(request.app.state, "guards", {}).get(Stage.OUTPUT, [])
    output_pii = next((guard for guard in guards if guard.name == "output.pii"), None)
    policy = await active_policy(request, str(current_user.tenant_id))
    return await service.decide(
        session, current_user, task_id, body,
        output_pii=output_pii, pii_config=policy.cfg("output.pii"),
    )
