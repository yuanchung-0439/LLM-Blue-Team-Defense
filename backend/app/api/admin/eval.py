"""評測資料集列表與建立 API。"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.core.deps import Session, require_role
from app.db.models import EvalDataset, EvalSample, User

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


@router.get("/datasets", response_model=list[EvalDatasetResponse])
async def list_datasets(session: Session, current_user: EvalUser) -> list[EvalDatasetResponse]:
    """列出所有評測資料集與各自樣本數。"""
    del current_user
    rows = (
        await session.execute(
            select(EvalDataset, func.count(EvalSample.id))
            .outerjoin(EvalSample, EvalSample.dataset_id == EvalDataset.id)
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
    del current_user
    dataset = await session.scalar(select(EvalDataset).where(EvalDataset.name == body.name))
    if dataset is None:
        dataset = EvalDataset(
            name=body.name,
            kind=body.kind,
            source=body.source,
            language=body.language,
            description=body.description,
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
        if source_id in existing:
            continue
        dumped = sample.model_dump(exclude_none=True)
        known = {"id", "prompt", "label", "technique", "expected_action", "context_docs"}
        meta = {key: value for key, value in dumped.items() if key not in known}
        meta["source_id"] = source_id
        session.add(
            EvalSample(
                dataset_id=dataset.id,
                prompt=sample.prompt,
                label=sample.label,
                technique=sample.technique,
                expected_action=sample.expected_action,
                context_docs=sample.context_docs,
                meta=meta,
            )
        )
        existing.add(source_id)
    await session.commit()
    return _response(dataset, len(existing))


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
