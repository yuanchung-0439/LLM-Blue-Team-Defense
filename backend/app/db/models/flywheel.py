"""飛輪候選與黃金資料集。"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FlywheelCandidate(Base):
    __tablename__ = "flywheel_candidates"
    __table_args__ = (
        CheckConstraint("label IN ('attack', 'benign')", name="label_allowed"),
        CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name="status_allowed"),
        Index("ix_flywheel_candidates_queue", "tenant_id", "status", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    review_task_id: Mapped[UUID] = mapped_column(
        ForeignKey("review_tasks.id", ondelete="CASCADE"), unique=True,
    )
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    risk_level: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"),
    )
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GoldenDataset(Base):
    __tablename__ = "golden_datasets"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'sealed')", name="status_allowed"),
        UniqueConstraint("tenant_id", "version"),
        Index(
            "uq_golden_datasets_draft", "tenant_id", unique=True,
            postgresql_where=text("status = 'draft'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    version: Mapped[int]
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"),
    )
    sealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    eval_dataset_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("eval_datasets.id", ondelete="SET NULL"), unique=True,
    )
    memory_imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GoldenItem(Base):
    __tablename__ = "golden_items"
    __table_args__ = (
        CheckConstraint("label IN ('attack', 'benign')", name="label_allowed"),
        Index("ix_golden_items_dataset_id", "dataset_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("golden_datasets.id", ondelete="CASCADE"))
    source_candidate_id: Mapped[UUID] = mapped_column(
        ForeignKey("flywheel_candidates.id"), unique=True,
    )
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"),
    )
