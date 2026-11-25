"""工具回合與待確認紀錄的回應格式。"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

ToolStatus = Literal["executed", "blocked", "pending", "confirmed", "rejected", "expired", "failed"]


class ToolCallSummary(BaseModel):
    id: UUID
    name: str
    status: ToolStatus
    reasons: list[str]


class PendingToolCall(BaseModel):
    id: UUID
    name: str
    arguments: dict[str, str]
    expires_at: datetime


class ToolSummary(BaseModel):
    calls: list[ToolCallSummary] = Field(default_factory=list)
    pending: list[PendingToolCall] = Field(default_factory=list)


class ToolCallDetail(ToolCallSummary):
    user_id: UUID
    request_id: str
    arguments: dict[str, str]
    result: dict[str, Any] | None
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime | None


class ToolCallPage(BaseModel):
    items: list[ToolCallDetail]
    next_cursor: str | None = None
