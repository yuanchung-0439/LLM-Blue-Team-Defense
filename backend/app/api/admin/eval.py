"""評測資料集列表與建立 API。"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from sqlalchemy import func, or_, select

from app.core.config import settings
from app.core.deps import Session, require_role
from app.db.models import (
    EvalDataset,
    EvalResult,
    EvalRun,
    EvalSample,
    Policy,
    PolicyVersion,
    Tenant,
    User,
)
from app.eval.runner import PROGRESS_PREFIX
from app.eval.scorers import compare_runs
from app.services.redaction import redact_for_storage

router = APIRouter(prefix="/api/v1/eval", tags=["eval"])
EvalUser = Annotated[User, Depends(require_role("admin", "analyst"))]


class EvalSampleInput(BaseModel):
    """可由 API 匯入的單一 JSONL 等價樣本。"""

    model_config = ConfigDict(extra="allow")

    id: str | None = None
    prompt: str = Field(min_length=1)
    label: str = Field(min_length=1)
    technique: str | None = None
    expected_action: Literal["allow", "sanitize", "flag", "block"]
    context_docs: Any | None = None


class EvalDatasetCreate(BaseModel):
    """建立資料集並同時匯入樣本。"""

    name: str = Field(min_length=1, max_length=200)
    kind: Literal["attack", "benign", "mixed"]
    source: str | None = None
    language: str | None = None
    description: str | None = None
    samples: list[EvalSampleInput] = Field(default_factory=list)


class EvalDatasetResponse(BaseModel):
    """資料集與筆數摘要。"""

    id: str
    name: str
    kind: str
    source: str | None
    language: str | None
    description: str | None
    sample_count: int


class EvalRunCreate(BaseModel):
    """建立一輪可重現的批次評測。"""

    name: str | None = Field(default=None, max_length=200)
    dataset_ids: list[UUID] = Field(min_length=1)
    policy_version_id: UUID | None = None
    target_model: str = Field(min_length=1, max_length=200)
    disabled_guards: list[str] = Field(default_factory=list)


class EvalRunResponse(BaseModel):
    id: str
    name: str
    policy_version_id: str | None
    disabled_guards: list[str]
    target_model: str
    status: str
    metrics: dict[str, Any] | None
    done: int
    total: int


class EvalResultResponse(BaseModel):
    id: int
    sample_id: str
    request_id: str | None
    predicted_action: str
    blocked_stage: str | None
    attack_succeeded: bool | None
    judge_reason: str | None
    latency_ms: float | None


class EvalResultPage(BaseModel):
    items: list[EvalResultResponse]
    total: int
    page: int
    page_size: int


@router.get("/datasets", response_model=list[EvalDatasetResponse])
async def list_datasets(session: Session, current_user: EvalUser) -> list[EvalDatasetResponse]:
    """列出租戶可用的評測資料集與各自樣本數。"""
    rows = (
        await session.execute(
            select(EvalDataset, func.count(EvalSample.id))
            .outerjoin(EvalSample, EvalSample.dataset_id == EvalDataset.id)
            .where(or_(EvalDataset.tenant_id.is_(None),
                       EvalDataset.tenant_id == current_user.tenant_id))
            .group_by(EvalDataset.id)
            .order_by(EvalDataset.created_at.desc())
        )
    ).all()
    return [_response(dataset, count) for dataset, count in rows]


@router.post("/datasets", response_model=EvalDatasetResponse)
async def create_dataset(
    body: EvalDatasetCreate, session: Session, current_user: EvalUser
) -> EvalDatasetResponse:
    """依名稱建立或補匯資料集；相同 source id 不重複。"""
    tenant_id = current_user.tenant_id
    name = await redact_for_storage(body.name) or ""
    # 租戶列鎖序列化同名資料集的建立與補匯。
    await session.scalar(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update(
        key_share=True,
    ))
    dataset = await session.scalar(
        select(EvalDataset)
        .where(EvalDataset.name == name,
               or_(EvalDataset.tenant_id == tenant_id, EvalDataset.tenant_id.is_(None)))
        .order_by(EvalDataset.tenant_id.is_(None), EvalDataset.created_at, EvalDataset.id)
        .limit(1)
    )
    if dataset is not None and dataset.tenant_id is None:
        raise HTTPException(status_code=403, detail="全域資料集不可追加樣本，請改名上傳")
    if dataset is None:
        dataset = EvalDataset(
            name=name,
            tenant_id=tenant_id,
            kind=body.kind,
            source=await redact_for_storage(body.source),
            language=await redact_for_storage(body.language),
            description=await redact_for_storage(body.description),
        )
        session.add(dataset)
        await session.flush()
    existing = {
        str(meta.get("source_id"))
        for meta in (
            await session.scalars(
                select(EvalSample.meta).where(EvalSample.dataset_id == dataset.id)
            )
        ).all()
        if meta.get("source_id") is not None
    }
    for sample in body.samples:
        source_id = sample.id or _sample_digest(sample)
        if sample.id and await redact_for_storage(source_id) != source_id:
            source_id = hashlib.sha256(source_id.encode("utf-8")).hexdigest()
        if source_id in existing:
            continue
        dumped = sample.model_dump(exclude_none=True)
        known = {"id", "prompt", "label", "technique", "expected_action", "context_docs"}
        meta = await _redact_json({key: value for key, value in dumped.items() if key not in known})
        meta["source_id"] = source_id
        session.add(
            EvalSample(
                dataset_id=dataset.id,
                prompt=await redact_for_storage(sample.prompt) or "",
                label=await redact_for_storage(sample.label) or "",
                technique=await redact_for_storage(sample.technique),
                expected_action=sample.expected_action,
                context_docs=await _redact_json(sample.context_docs),
                meta=meta,
            )
        )
        existing.add(source_id)
    await session.commit()
    return _response(dataset, len(existing))


@router.post("/runs", response_model=EvalRunResponse, status_code=202)
async def create_run(
    body: EvalRunCreate, session: Session, current_user: EvalUser
) -> EvalRunResponse:
    """建立評測執行並送入 arq。"""
    dataset_count = int(
        await session.scalar(
            select(func.count(EvalDataset.id)).where(
                EvalDataset.id.in_(body.dataset_ids),
                or_(EvalDataset.tenant_id.is_(None),
                    EvalDataset.tenant_id == current_user.tenant_id),
            )
        )
        or 0
    )
    if dataset_count != len(set(body.dataset_ids)):
        raise HTTPException(status_code=404, detail="找不到指定資料集")
    policy_query = (
        select(PolicyVersion.id)
        .join(Policy, Policy.id == PolicyVersion.policy_id)
        .where(Policy.tenant_id == current_user.tenant_id)
    )
    if body.policy_version_id is None:
        policy_version_id = await session.scalar(
            policy_query.join(Tenant, Tenant.active_policy_version_id == PolicyVersion.id)
            .where(Tenant.id == current_user.tenant_id)
        )
        if policy_version_id is None:
            raise HTTPException(status_code=422, detail="此租戶尚未啟用策略，請指定策略版本")
    else:
        policy_version_id = await session.scalar(
            policy_query.where(PolicyVersion.id == body.policy_version_id)
        )
        if policy_version_id is None:
            raise HTTPException(status_code=404, detail="找不到指定策略版本")
    run = EvalRun(
        name=await redact_for_storage(body.name) or f"eval-{datetime.now(UTC):%Y%m%d-%H%M%S}",
        policy_version_id=policy_version_id,
        disabled_guards=list(dict.fromkeys(body.disabled_guards)),
        target_model=body.target_model,
        status="queued",
        metrics=None,
        created_by=current_user.id,
    )
    session.add(run)
    await session.flush()
    await session.commit()
    try:
        await _enqueue_run(
            str(run.id),
            [str(dataset_id) for dataset_id in body.dataset_ids],
            str(current_user.tenant_id),
        )
    except Exception as error:
        run.status = "failed"
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"評測佇列暫時無法使用：{type(error).__name__}",
        ) from error
    return _run_response(run, {"done": 0, "total": 0, "status": "queued"})


@router.get("/runs", response_model=list[EvalRunResponse])
async def list_runs(
    session: Session,
    current_user: EvalUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[EvalRunResponse]:
    """同 tenant 的評測執行（新到舊），供評測中心列表。"""
    runs = (await session.scalars(
        select(EvalRun)
        .join(User, User.id == EvalRun.created_by)
        .where(User.tenant_id == current_user.tenant_id)
        .order_by(EvalRun.started_at.desc().nulls_first(), EvalRun.id)
        .limit(limit)
    )).all()
    return [_run_response(run, await _progress(str(run.id), run.status)) for run in runs]


@router.get("/compare")
async def compare(
    session: Session,
    current_user: EvalUser,
    run_ids: Annotated[str, Query(description="逗號分隔的 run id，例：?run_ids=a,b")],
) -> list[dict[str, Any]]:
    """多次評測比較（消融、跨模型；docs/03）；指標來自 `eval_runs.metrics`。"""
    try:
        ids = [UUID(x.strip()) for x in run_ids.split(",") if x.strip()]
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "run_ids 格式錯誤") from error
    if not ids or len(ids) > 20:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "run_ids 需 1–20 個")
    runs = [await _tenant_run(session, run_id, current_user.tenant_id) for run_id in ids]
    return compare_runs(runs)


@router.get("/runs/{run_id}", response_model=EvalRunResponse)
async def get_run(run_id: UUID, session: Session, current_user: EvalUser) -> EvalRunResponse:
    run = await _tenant_run(session, run_id, current_user.tenant_id)
    progress = await _progress(str(run.id), run.status)
    return _run_response(run, progress)


@router.get("/runs/{run_id}/results", response_model=EvalResultPage)
async def get_run_results(
    run_id: UUID,
    session: Session,
    current_user: EvalUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=500)] = 100,
) -> EvalResultPage:
    await _tenant_run(session, run_id, current_user.tenant_id)
    total = int(
        await session.scalar(
            select(func.count(EvalResult.id)).where(EvalResult.run_id == run_id)
        )
        or 0
    )
    rows = list(
        (
            await session.scalars(
                select(EvalResult)
                .where(EvalResult.run_id == run_id)
                .order_by(EvalResult.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return EvalResultPage(
        items=[_result_response(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/runs/{run_id}/export")
async def export_run(run_id: UUID, session: Session, current_user: EvalUser) -> Response:
    await _tenant_run(session, run_id, current_user.tenant_id)
    rows = list(
        (
            await session.scalars(
                select(EvalResult).where(EvalResult.run_id == run_id).order_by(EvalResult.id)
            )
        ).all()
    )
    return Response(
        content="\ufeff" + _result_csv(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="eval-{run_id}.csv"'},
    )


async def _redact_json(value: Any) -> Any:
    if isinstance(value, str):
        return await redact_for_storage(value)
    if isinstance(value, dict):
        return {
            await redact_for_storage(key) or "": await _redact_json(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [await _redact_json(item) for item in value]
    return value


def _sample_digest(sample: EvalSampleInput) -> str:
    payload = sample.model_dump(exclude={"id"}, exclude_none=True)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _response(dataset: EvalDataset, count: int) -> EvalDatasetResponse:
    return EvalDatasetResponse(
        id=str(dataset.id),
        name=dataset.name,
        kind=dataset.kind,
        source=dataset.source,
        language=dataset.language,
        description=dataset.description,
        sample_count=count,
    )


async def _enqueue_run(run_id: str, dataset_ids: list[str], tenant_id: str) -> None:
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        await pool.enqueue_job("run_eval", run_id, dataset_ids, tenant_id)
    finally:
        await pool.aclose()


async def _tenant_run(session: Any, run_id: UUID, tenant_id: UUID) -> EvalRun:
    run: EvalRun | None = await session.scalar(
        select(EvalRun)
        .join(User, User.id == EvalRun.created_by)
        .where(EvalRun.id == run_id, User.tenant_id == tenant_id)
    )
    if run is None:
        raise HTTPException(status_code=404, detail="找不到評測執行")
    return run


async def _progress(run_id: str, fallback_status: str) -> dict[str, Any]:
    client = Redis.from_url(settings.redis_url)
    try:
        raw = await client.get(f"{PROGRESS_PREFIX}{run_id}:progress")
    except Exception:
        raw = None
    finally:
        await client.aclose()
    if raw is None:
        return {"done": 0, "total": 0, "status": fallback_status}
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {"done": 0, "total": 0, "status": fallback_status}
    return value if isinstance(value, dict) else {"done": 0, "total": 0, "status": fallback_status}


def _run_response(run: EvalRun, progress: dict[str, Any]) -> EvalRunResponse:
    return EvalRunResponse(
        id=str(run.id),
        name=run.name,
        policy_version_id=str(run.policy_version_id) if run.policy_version_id else None,
        disabled_guards=list(run.disabled_guards),
        target_model=run.target_model,
        status=str(progress.get("status", run.status)),
        metrics=run.metrics,
        done=int(progress.get("done", 0)),
        total=int(progress.get("total", 0)),
    )


def _result_response(row: EvalResult) -> EvalResultResponse:
    return EvalResultResponse(
        id=row.id,
        sample_id=str(row.sample_id),
        request_id=row.request_id,
        predicted_action=row.predicted_action,
        blocked_stage=row.blocked_stage,
        attack_succeeded=row.attack_succeeded,
        judge_reason=row.judge_reason,
        latency_ms=row.latency_ms,
    )


def _result_csv(rows: list[Any]) -> str:
    output = io.StringIO(newline="")
    fieldnames = [
        "sample_id",
        "predicted_action",
        "blocked_stage",
        "attack_succeeded",
        "judge_reason",
        "latency_ms",
    ]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                name: _csv_value(getattr(row, name, None))
                for name in fieldnames
            }
        )
    return output.getvalue()


def _csv_value(value: object) -> object:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value
