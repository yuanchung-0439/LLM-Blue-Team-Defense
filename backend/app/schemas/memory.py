"""記憶 API 與閘道回傳格式。"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

MemoryKind = Literal["user", "example"]


class MemoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: MemoryKind
    user_id: UUID | None
    username: str | None
    content: str
    source: Literal["chat", "flywheel"]
    created_at: datetime
    expires_at: datetime | None
    expired: bool


class MemoryPage(BaseModel):
    items: list[MemoryResponse]
    next_cursor: str | None


class MemorySummary(BaseModel):
    saved: bool = False
    memory_id: UUID | None = None
    reason: str | None = None
    recalled: int = 0
