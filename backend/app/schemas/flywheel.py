"""飛輪候選、黃金資料集與項目的 API 格式。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Label = Literal["attack", "benign"]
CandidateStatus = Literal["pending", "accepted", "rejected"]
DatasetStatus = Literal["draft", "sealed"]
ExportFormat = Literal["chat", "classifier"]


class CandidateDecision(BaseModel):
    action: Literal["accept", "reject"]
    question: str | None = None
    answer: str | None = None
    label: Label | None = None


class Candidate(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    review_task_id: UUID
    question: str
    answer: str
    label: Label
    suggested_label: Label
    risk_level: Literal["low", "medium", "high"]
    status: CandidateStatus
    created_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None


class CandidateCounts(BaseModel):
    pending: int = 0
    accepted: int = 0
    rejected: int = 0


class CandidatePage(BaseModel):
    items: list[Candidate]
    next_cursor: str | None
    counts: CandidateCounts


class Dataset(BaseModel):
    id: UUID
    version: int
    status: DatasetStatus
    item_count: int
    attack_count: int
    benign_count: int
    created_at: datetime
    sealed_at: datetime | None


class Item(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question: str
    answer: str
    label: Label
    source_candidate_id: UUID
    created_at: datetime


class EvalConversion(BaseModel):
    eval_dataset_id: UUID
    samples: int


class SkippedMemoryItem(BaseModel):
    item_id: UUID
    reason: Literal["pii_blocked", "injection_detected"]


class MemoryConversion(BaseModel):
    created: int
    skipped: list[SkippedMemoryItem] = Field(default_factory=list)
