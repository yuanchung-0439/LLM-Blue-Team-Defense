"""閘道人工作業的審查任務。"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from app.db.base import Base


class ReviewVector(UserDefinedType[list[float]]):
    """pgvector 欄位，以向量文字格式與 asyncpg 交換資料。"""

    cache_ok = True

    def get_col_spec(self, **kw: Any) -> str:
        return "vector(1024)"

    def bind_processor(self, dialect: Any) -> Any:
        def process(value: list[float] | None) -> str | None:
            return str(value) if value is not None else None

        return process

    def result_processor(self, dialect: Any, coltype: Any) -> Any:
        def process(value: str | None) -> list[float] | None:
            return [float(part) for part in value[1:-1].split(",")] if value is not None else None

        return process


class ReviewTask(Base):
    __tablename__ = "review_tasks"
    __table_args__ = (
        CheckConstraint("risk_level IN ('low', 'medium', 'high')", name="ck_review_tasks_risk"),
        CheckConstraint("mode IN ('post', 'hold')", name="ck_review_tasks_mode"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'edited', 'rejected', 'reused')",
            name="ck_review_tasks_status",
        ),
        Index("ix_review_tasks_queue", "tenant_id", "status", "risk_level", "created_at"),
        Index("ix_review_tasks_hash", "tenant_id", "question_hash"),
        Index("ix_review_tasks_embedding", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    request_id: Mapped[str] = mapped_column(
        Text, ForeignKey("requests.id", ondelete="CASCADE"), unique=True,
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    policy_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("policy_versions.id"))
    risk_level: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    reasons: Mapped[list[str]] = mapped_column(JSONB)
    triggered: Mapped[list[dict[str, str]]] = mapped_column(JSONB)
    user_message: Mapped[str] = mapped_column(Text)
    draft_reply: Mapped[str | None] = mapped_column(Text)
    suggested_action: Mapped[str] = mapped_column(Text)
    final_reply: Mapped[str | None] = mapped_column(Text)
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    comment: Mapped[str | None] = mapped_column(Text)
    reused_from: Mapped[UUID | None] = mapped_column(
        ForeignKey("review_tasks.id", ondelete="SET NULL"),
    )
    question_hash: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(ReviewVector(), deferred=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"),
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
