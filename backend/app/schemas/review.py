"""人工審查的管理端與使用端資料格式。"""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.policy.models import ReviewMode
from app.review.types import RiskLevel, SuggestedAction

ReviewStatus = Literal["pending", "approved", "edited", "rejected", "reused"]
ResolvedStatus = Literal["approved", "edited", "rejected"]


class UserReview(BaseModel):
    id: UUID
    status: ReviewStatus
    risk_level: RiskLevel
    final_reply: str | None
    decided_at: datetime | None


class ReviewTrigger(BaseModel):
    guard: str
    action: str


class ReviewTaskResponse(UserReview):
    request_id: str
    tenant_id: UUID
    user_id: UUID | None
    username: str | None
    mode: ReviewMode
    reasons: list[str]
    triggered: list[ReviewTrigger]
    user_message: str
    draft_reply: str | None
    suggested_action: SuggestedAction
    reviewer: str | None
    comment: str | None
    reused_from: UUID | None
    created_at: datetime


class ReviewDecision(BaseModel):
    action: Literal["approve", "edit", "reject"]
    reply: str | None = None
    comment: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_edit_reply(self) -> Self:
        if self.action == "edit" and self.reply is None:
            raise ValueError("修改後送出必須提供回覆")
        return self
