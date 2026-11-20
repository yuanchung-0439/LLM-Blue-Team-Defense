"""租戶飛輪候選、資料集與匯出端點。"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, tuple_

from app.api.gateway import active_policy
from app.core.deps import Session, require_role
from app.db.models import FlywheelCandidate, GoldenDataset, ReviewTask, User
from app.flywheel import service
from app.guards.base import BaseGuard, Stage
from app.memory.service import MemoryEmbeddingError
from app.schemas.flywheel import (
    Candidate,
    CandidateCounts,
    CandidateDecision,
    CandidatePage,
    CandidateStatus,
    Dataset,
    EvalConversion,
    ExportFormat,
    Item,
    MemoryConversion,
)

router = APIRouter(prefix="/api/v1/flywheel", tags=["flywheel"])
Operator = Annotated[User, Depends(require_role("admin", "analyst"))]
Admin = Annotated[User, Depends(require_role("admin"))]


def _candidate_response(candidate: FlywheelCandidate, review_status: str | None) -> Candidate:
    return Candidate.model_validate({
        **vars(candidate), "suggested_label": "attack" if review_status == "rejected" else "benign",
    })


@router.get("/candidates")
async def list_candidates(
    session: Session,
    actor: Operator,
    status: CandidateStatus | Literal[""] | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | Literal[""] | None = None,
) -> CandidatePage:
    tenant = FlywheelCandidate.tenant_id == actor.tenant_id
    query = select(FlywheelCandidate, ReviewTask.status).join(ReviewTask).where(tenant)
    if status:
        query = query.where(FlywheelCandidate.status == status)
    if cursor:
        previous = await session.scalar(select(FlywheelCandidate).where(
            tenant, FlywheelCandidate.id == cursor,
        ))
        if previous is None:
            raise HTTPException(status_code=422, detail="無效的分頁游標")
        query = query.where(
            tuple_(FlywheelCandidate.created_at, FlywheelCandidate.id)
            < (previous.created_at, cursor),
        )
    rows = (await session.execute(query.order_by(
        FlywheelCandidate.created_at.desc(), FlywheelCandidate.id.desc(),
    ).limit(limit + 1))).all()
    counts = await session.execute(
        select(FlywheelCandidate.status, func.count()).where(tenant)
        .group_by(FlywheelCandidate.status),
    )
    return CandidatePage(
        items=[_candidate_response(*row) for row in rows[:limit]],
        next_cursor=str(rows[limit - 1][0].id) if len(rows) > limit else None,
        counts=CandidateCounts.model_validate({status: count for status, count in counts}),
    )


@router.post("/candidates/{candidate_id}/decision")
async def decide_candidate(
    candidate_id: UUID, body: CandidateDecision, session: Session, actor: Operator,
) -> Candidate:
    candidate = await service.decide(session, actor, candidate_id, body)
    review_status = await session.scalar(select(ReviewTask.status).where(
        ReviewTask.id == candidate.review_task_id,
    ))
    return _candidate_response(candidate, review_status)


@router.get("/datasets")
async def list_datasets(session: Session, actor: Operator) -> list[Dataset]:
    rows = await session.execute(service.dataset_counts().where(
        GoldenDataset.tenant_id == actor.tenant_id,
    ).order_by(GoldenDataset.version.desc()))
    return [service.dataset_response(*row) for row in rows]


@router.get("/datasets/{dataset_id}/items")
async def list_items(dataset_id: UUID, session: Session, actor: Operator) -> list[Item]:
    await service.get_dataset(session, actor.tenant_id, dataset_id)
    return [Item.model_validate(row) for row in await session.scalars(
        service.items_query(dataset_id),
    )]


@router.delete("/datasets/{dataset_id}/items/{item_id}", status_code=204)
async def delete_item(dataset_id: UUID, item_id: UUID, session: Session, actor: Operator) -> None:
    await service.delete_item(session, actor, dataset_id, item_id)


@router.post("/datasets/{dataset_id}/seal")
async def seal(dataset_id: UUID, session: Session, actor: Operator) -> Dataset:
    return await service.seal(session, actor, dataset_id)


@router.get("/datasets/{dataset_id}/export", response_class=StreamingResponse)
async def export(
    dataset_id: UUID, session: Session, actor: Operator, format: ExportFormat = "chat",
) -> StreamingResponse:
    version = await service.prepare_export(session, actor, dataset_id, format)
    return StreamingResponse(
        service.export_lines(session, dataset_id, format),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="golden-v{version}-{format}.jsonl"'},
    )


@router.post("/datasets/{dataset_id}/to-eval")
async def to_eval(dataset_id: UUID, session: Session, actor: Operator) -> EvalConversion:
    return await service.to_eval(session, actor, dataset_id)


@router.post("/datasets/{dataset_id}/to-memory")
async def to_memory(
    dataset_id: UUID, request: Request, session: Session, actor: Admin,
) -> MemoryConversion:
    policy = await active_policy(request, str(actor.tenant_id))
    guards: dict[Stage, list[BaseGuard]] = getattr(request.app.state, "guards", {})
    try:
        return await service.to_memory(session, actor, dataset_id, guards, policy)
    except service.PublicationGuardUnavailable as exc:
        await session.rollback()
        raise HTTPException(status_code=503, detail="發布檢查暫時無法使用") from exc
    except MemoryEmbeddingError as exc:
        await session.rollback()
        raise HTTPException(status_code=503, detail="記憶向量服務暫時無法使用") from exc
