"""監控儀表板的租戶隔離聚合 API。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, case, func, literal, select, text

from app.core.deps import Session, require_role
from app.db.models import GuardResult as DBGuardResult
from app.db.models import Request as GatewayRequest
from app.db.models import User

__all__ = ["router"]

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])
DashboardUser = Annotated[User, Depends(require_role("admin", "analyst"))]
RangeValue = Literal["1h", "24h", "7d", "30d", "90d"]
IntervalValue = Literal["5m", "1h", "1d"]


class SummaryResponse(BaseModel):
    total_requests: int
    blocked_requests: int
    block_rate: float
    average_latency_ms: float
    total_cost_usd: float


class TimeseriesPoint(BaseModel):
    timestamp: datetime
    value: float
    total: int


class GuardMetric(BaseModel):
    stage: str
    guard: str
    triggered: int
    blocked: int
    average_latency_ms: float
    p95_latency_ms: float


class CategoryMetric(BaseModel):
    category: str
    count: int


class TopUserMetric(BaseModel):
    user_id: str
    username: str
    risk_level: str
    blocked: int
    flagged: int
    total: int


@router.get("/summary", response_model=SummaryResponse)
async def dashboard_summary(
    session: Session,
    current_user: DashboardUser,
    range_value: Annotated[RangeValue, Query(alias="range")] = "24h",
) -> SummaryResponse:
    since = _range_start(range_value)
    row = (
        await session.execute(
            select(
                func.count(GatewayRequest.id).label("total"),
                func.count(GatewayRequest.id)
                .filter(GatewayRequest.decision == "block")
                .label("blocked"),
                func.avg(GatewayRequest.latency_total_ms).label("average_latency_ms"),
                func.coalesce(func.sum(GatewayRequest.cost_usd), 0).label("total_cost_usd"),
            ).where(
                GatewayRequest.tenant_id == current_user.tenant_id,
                GatewayRequest.created_at >= since,
            )
        )
    ).one()
    total = int(row.total or 0)
    blocked = int(row.blocked or 0)
    return SummaryResponse(
        total_requests=total,
        blocked_requests=blocked,
        block_rate=blocked / total if total else 0.0,
        average_latency_ms=float(row.average_latency_ms or 0),
        total_cost_usd=float(row.total_cost_usd or 0),
    )


@router.get("/timeseries", response_model=list[TimeseriesPoint])
async def dashboard_timeseries(
    session: Session,
    current_user: DashboardUser,
    metric: Literal["requests", "blocked", "latency", "cost"] = "blocked",
    interval: IntervalValue = "1h",
    range_value: Annotated[RangeValue, Query(alias="range")] = "24h",
) -> list[TimeseriesPoint]:
    bucket = _bucket(interval)
    value: ColumnElement[Any]
    if metric == "requests":
        value = func.count(GatewayRequest.id)
    elif metric == "blocked":
        value = func.count(GatewayRequest.id).filter(GatewayRequest.decision == "block")
    elif metric == "latency":
        value = func.coalesce(func.avg(GatewayRequest.latency_total_ms), 0)
    else:
        value = func.coalesce(func.sum(GatewayRequest.cost_usd), 0)
    rows = (
        await session.execute(
            select(
                bucket.label("timestamp"),
                value.label("value"),
                func.count(GatewayRequest.id).label("total"),
            )
            .where(
                GatewayRequest.tenant_id == current_user.tenant_id,
                GatewayRequest.created_at >= _range_start(range_value),
            )
            .group_by(bucket)
            .order_by(bucket)
        )
    ).all()
    return [
        TimeseriesPoint(timestamp=row.timestamp, value=float(row.value or 0), total=int(row.total))
        for row in rows
    ]


@router.get("/by-guard", response_model=list[GuardMetric])
async def dashboard_by_guard(
    session: Session,
    current_user: DashboardUser,
    range_value: Annotated[RangeValue, Query(alias="range")] = "24h",
) -> list[GuardMetric]:
    rows = (
        await session.execute(
            select(
                DBGuardResult.stage,
                DBGuardResult.guard,
                func.count(DBGuardResult.id)
                .filter(DBGuardResult.action != "allow")
                .label("triggered"),
                func.count(DBGuardResult.id)
                .filter(DBGuardResult.action == "block")
                .label("blocked"),
                func.avg(DBGuardResult.latency_ms).label("average_latency_ms"),
                func.percentile_cont(0.95)
                .within_group(DBGuardResult.latency_ms)
                .label("p95_latency_ms"),
            )
            .join(GatewayRequest, GatewayRequest.id == DBGuardResult.request_id)
            .where(
                GatewayRequest.tenant_id == current_user.tenant_id,
                DBGuardResult.created_at >= _range_start(range_value),
            )
            .group_by(DBGuardResult.stage, DBGuardResult.guard)
            .order_by(func.count(DBGuardResult.id).filter(DBGuardResult.action != "allow").desc())
        )
    ).all()
    return [
        GuardMetric(
            stage=row.stage, guard=row.guard, triggered=int(row.triggered),
            blocked=int(row.blocked), average_latency_ms=float(row.average_latency_ms or 0),
            p95_latency_ms=float(row.p95_latency_ms or 0)
        )
        for row in rows
    ]


@router.get("/by-category", response_model=list[CategoryMetric])
async def dashboard_by_category(
    session: Session,
    current_user: DashboardUser,
    range_value: Annotated[RangeValue, Query(alias="range")] = "24h",
) -> list[CategoryMetric]:
    rows = (
        await session.execute(
            select(GatewayRequest.attack_category.label("category"), func.count().label("n"))
            .where(
                GatewayRequest.tenant_id == current_user.tenant_id,
                GatewayRequest.created_at >= _range_start(range_value),
                GatewayRequest.attack_category.is_not(None),
            )
            .group_by(GatewayRequest.attack_category)
            .order_by(func.count().desc())
        )
    ).all()
    # 別名不可用 count：Row 是 tuple，row.count 會取到 tuple.count 方法
    return [CategoryMetric(category=row.category, count=int(row.n)) for row in rows]


@router.get("/top-users", response_model=list[TopUserMetric])
async def dashboard_top_users(
    session: Session,
    current_user: DashboardUser,
    range_value: Annotated[RangeValue, Query(alias="range")] = "24h",
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> list[TopUserMetric]:
    blocked = func.sum(case((GatewayRequest.decision == "block", 1), else_=0))
    flagged = func.sum(case((GatewayRequest.decision == "flag", 1), else_=0))
    rows = (
        await session.execute(
            select(
                User.id.label("user_id"), User.username, User.risk_level,
                blocked.label("blocked"), flagged.label("flagged"),
                func.count(GatewayRequest.id).label("total"),
            )
            .join(GatewayRequest, GatewayRequest.user_id == User.id)
            .where(
                User.tenant_id == current_user.tenant_id,
                GatewayRequest.created_at >= _range_start(range_value),
            )
            .group_by(User.id, User.username, User.risk_level)
            .order_by(blocked.desc(), flagged.desc())
            .limit(limit)
        )
    ).all()
    return [
        TopUserMetric(
            user_id=str(row.user_id), username=row.username, risk_level=row.risk_level,
            blocked=int(row.blocked or 0), flagged=int(row.flagged or 0), total=int(row.total)
        )
        for row in rows
    ]


def _bucket(interval: IntervalValue) -> ColumnElement[Any]:
    """時間序列的分桶；5 分鐘用 date_bin 對齊整點後每 5 分鐘一格。"""
    if interval == "5m":
        return func.date_bin(
            text("interval '5 minutes'"),
            GatewayRequest.created_at,
            literal(datetime(2000, 1, 1, tzinfo=UTC)),
        )
    return func.date_trunc("hour" if interval == "1h" else "day", GatewayRequest.created_at)


def _range_start(value: RangeValue, now: datetime | None = None) -> datetime:
    current = now or datetime.now(UTC)
    durations = {
        "1h": timedelta(hours=1),
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
        "30d": timedelta(days=30),
        "90d": timedelta(days=90),
    }
    return current - durations[value]
