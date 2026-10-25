"""請求、Guard 結果、安全事件與人工審核 API。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import Select, exists, func, select

from app.core.deps import Session, require_role
from app.db.models import GuardResult as DBGuardResult
from app.db.models import Request as GatewayRequest
from app.db.models import Review, SecurityEvent, User

__all__ = ["router"]

router = APIRouter(prefix="/api/v1/events", tags=["events"])
EventUser = Annotated[User, Depends(require_role("admin", "analyst"))]
DecisionValue = Literal["allow", "sanitize", "flag", "block"]


class RequestFilters(BaseModel):
    since: datetime | None = None
    until: datetime | None = None
    decision: DecisionValue | None = None
    stage: str | None = None
    category: str | None = None
    user_id: UUID | None = None


class RequestSummary(BaseModel):
    id: str
    user_id: str | None
    model: str
    decision: str
    blocked_stage: str | None
    attack_category: str | None
    risk_score: float | None
    latency_total_ms: int | None
    created_at: datetime


class RequestPage(BaseModel):
    items: list[RequestSummary]
    total: int
    page: int
    page_size: int


class GuardResultResponse(BaseModel):
    seq: int
    stage: str
    guard: str
    direction: str
    action: str
    score: float | None
    reasons: list[object]
    findings: list[object]
    latency_ms: float
    error: str | None


class RequestDetail(RequestSummary):
    input_redacted: str | None
    output_redacted: str | None
    guard_results: list[GuardResultResponse]


class SecurityEventResponse(BaseModel):
    id: str
    request_id: str
    severity: str
    category: str
    summary: str
    status: str
    created_at: datetime


class SecurityEventPage(BaseModel):
    items: list[SecurityEventResponse]
    total: int
    page: int
    page_size: int


class ReviewInput(BaseModel):
    verdict: Literal["true_positive", "false_positive", "ignore"]
    comment: str | None = Field(default=None, max_length=2000)


class ReviewResponse(BaseModel):
    id: str
    event_id: str
    reviewer_id: str
    verdict: str
    comment: str | None
    created_at: datetime


@router.get("/requests", response_model=RequestPage)
async def list_requests(
    session: Session,
    current_user: EventUser,
    since: datetime | None = None,
    until: datetime | None = None,
    decision: DecisionValue | None = None,
    stage: str | None = None,
    category: str | None = None,
    user_id: UUID | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RequestPage:
    filters = RequestFilters(
        since=since, until=until, decision=decision, stage=stage,
        category=category, user_id=user_id
    )
    base = build_request_statement(current_user.tenant_id, filters)
    total = int(await session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    records = (
        await session.scalars(
            base.order_by(GatewayRequest.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return RequestPage(
        items=[_request_summary(item) for item in records],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/requests/{request_id}", response_model=RequestDetail)
async def get_request_detail(
    request_id: str, session: Session, current_user: EventUser
) -> RequestDetail:
    record = await session.scalar(
        select(GatewayRequest).where(
            GatewayRequest.id == request_id,
            GatewayRequest.tenant_id == current_user.tenant_id,
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="找不到請求")
    results = (
        await session.scalars(
            select(DBGuardResult)
            .where(DBGuardResult.request_id == request_id)
            .order_by(DBGuardResult.seq)
        )
    ).all()
    return _request_detail(record, list(results))


@router.get("/security", response_model=SecurityEventPage)
async def list_security_events(
    session: Session,
    current_user: EventUser,
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> SecurityEventPage:
    conditions = [GatewayRequest.tenant_id == current_user.tenant_id]
    if status_filter:
        conditions.append(SecurityEvent.status == status_filter)
    if severity:
        conditions.append(SecurityEvent.severity == severity)
    base = select(SecurityEvent).join(GatewayRequest).where(*conditions)
    total = int(await session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    records = (
        await session.scalars(
            base.order_by(SecurityEvent.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return SecurityEventPage(
        items=[_security_response(item) for item in records],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/review-queue", response_model=SecurityEventPage)
async def review_queue(
    session: Session,
    current_user: EventUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> SecurityEventPage:
    base = (
        select(SecurityEvent)
        .join(GatewayRequest)
        .where(
            GatewayRequest.tenant_id == current_user.tenant_id,
            GatewayRequest.decision == "flag",
            SecurityEvent.status == "open",
        )
    )
    total = int(await session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    records = (
        await session.scalars(
            base.order_by(SecurityEvent.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return SecurityEventPage(
        items=[_security_response(item) for item in records],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/security/{event_id}/review", response_model=ReviewResponse)
async def review_security_event(
    event_id: UUID, body: ReviewInput, session: Session, current_user: EventUser
) -> ReviewResponse:
    event = await session.scalar(
        select(SecurityEvent)
        .join(GatewayRequest)
        .where(
            SecurityEvent.id == event_id,
            GatewayRequest.tenant_id == current_user.tenant_id,
        )
    )
    if event is None:
        raise HTTPException(status_code=404, detail="找不到安全事件")
    existing = await session.scalar(select(Review).where(Review.event_id == event.id))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="此事件已完成審核")
    review = Review(
        event_id=event.id,
        reviewer_id=current_user.id,
        verdict=body.verdict,
        comment=body.comment,
    )
    session.add(review)
    event.status = "ignored" if body.verdict == "ignore" else "reviewed"
    await session.flush()
    response = _review_response(review)
    await session.commit()
    return response


def build_request_statement(
    tenant_id: UUID, filters: RequestFilters
) -> Select[Any]:
    conditions = [GatewayRequest.tenant_id == tenant_id]
    if filters.since is not None:
        conditions.append(GatewayRequest.created_at >= filters.since)
    if filters.until is not None:
        conditions.append(GatewayRequest.created_at <= filters.until)
    if filters.decision is not None:
        conditions.append(GatewayRequest.decision == filters.decision)
    if filters.category is not None:
        conditions.append(GatewayRequest.attack_category == filters.category)
    if filters.user_id is not None:
        conditions.append(GatewayRequest.user_id == filters.user_id)
    if filters.stage is not None:
        conditions.append(
            exists().where(
                DBGuardResult.request_id == GatewayRequest.id,
                DBGuardResult.stage == filters.stage,
                DBGuardResult.action != "allow",
            )
        )
    return select(GatewayRequest).where(*conditions)


def _request_summary(item: GatewayRequest) -> RequestSummary:
    return RequestSummary(
        id=item.id, user_id=str(item.user_id) if item.user_id else None, model=item.model,
        decision=item.decision, blocked_stage=item.blocked_stage,
        attack_category=item.attack_category, risk_score=item.risk_score,
        latency_total_ms=item.latency_total_ms, created_at=item.created_at
    )


def _request_detail(item: GatewayRequest, results: list[DBGuardResult]) -> RequestDetail:
    summary = _request_summary(item).model_dump()
    ordered = sorted(results, key=lambda result: result.seq)
    return RequestDetail(
        **summary,
        input_redacted=item.input_redacted,
        output_redacted=item.output_redacted,
        guard_results=[
            GuardResultResponse(
                seq=result.seq, stage=result.stage, guard=result.guard,
                direction=result.direction, action=result.action, score=result.score,
                reasons=result.reasons, findings=result.findings,
                latency_ms=result.latency_ms, error=result.error
            )
            for result in ordered
        ],
    )


def _security_response(item: SecurityEvent) -> SecurityEventResponse:
    return SecurityEventResponse(
        id=str(item.id), request_id=item.request_id, severity=item.severity,
        category=item.category, summary=item.summary, status=item.status,
        created_at=item.created_at
    )


def _review_response(item: Review) -> ReviewResponse:
    return ReviewResponse(
        id=str(item.id), event_id=str(item.event_id), reviewer_id=str(item.reviewer_id),
        verdict=item.verdict, comment=item.comment, created_at=item.created_at
    )
