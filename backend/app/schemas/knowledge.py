"""知識庫管理與檢索摘要的 API 格式。"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

DocumentSource = Literal["manual", "upload", "seed"]
DocumentStatus = Literal["processing", "ready", "quarantined", "failed"]
DOCUMENT_STATUSES = ("processing", "ready", "quarantined", "failed")


class DocumentInput(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    content: str = Field(min_length=1, max_length=200_000)
    source: DocumentSource
    acl_roles: list[str] | None = None
    tags: list[str] = Field(default_factory=list)
    filename: str | None = None


class DocumentInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    source: DocumentSource
    filename: str | None
    status: DocumentStatus
    trust_score: float
    chunk_count: int
    flagged_chunks: int
    acl_roles: list[str] | None
    tags: list[str]
    created_by: str | None
    created_at: datetime
    released_by: str | None
    released_at: datetime | None
    error: str | None


class InjectionSpan(BaseModel):
    start: int
    end: int
    kind: Literal["injection"]


class ChunkInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    index: int
    content: str
    injection_score: float
    flagged: bool
    pii_masked: int
    spans: list[InjectionSpan]


class DocumentDetail(DocumentInfo):
    chunks: list[ChunkInfo]


class DocumentPage(BaseModel):
    items: list[DocumentInfo]
    next_cursor: UUID | None
    counts: dict[str, int]


class RetrievedDocument(BaseModel):
    id: str
    title: str


class RetrievalSummary(BaseModel):
    retrieved: int = 0
    removed: int = 0
    docs: list[RetrievedDocument] = Field(default_factory=list)
