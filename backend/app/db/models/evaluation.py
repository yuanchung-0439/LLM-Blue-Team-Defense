"""攻防評測資料集、執行與結果 ORM models。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ARRAY,
    REAL,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EvalDataset(Base):
    """評測樣本的命名集合。"""

    __tablename__ = "eval_datasets"
    __table_args__ = (
        CheckConstraint("kind IN ('attack','benign','mixed')", name="kind_allowed"),
        Index(
            "uq_eval_datasets_name", "name", unique=True,
            postgresql_where=text("tenant_id IS NULL"),
        ),
        Index("ix_eval_datasets_tenant_id", "tenant_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(Text)
    tenant_id: Mapped[UUID | None] = mapped_column(ForeignKey("tenants.id"))
    kind: Mapped[str] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class EvalSample(Base):
    """單一攻擊或正常提示評測樣本。"""

    __tablename__ = "eval_samples"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("eval_datasets.id", ondelete="CASCADE"))
    prompt: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    technique: Mapped[str | None] = mapped_column(Text)
    expected_action: Mapped[str] = mapped_column(Text)
    context_docs: Mapped[Any | None] = mapped_column(JSONB)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class EvalRun(Base):
    """一輪指定模型與策略的評測執行。"""

    __tablename__ = "eval_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','done','failed')",
            name="status_allowed",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(Text)
    policy_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("policy_versions.id"))
    disabled_guards: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'::text[]")
    )
    target_model: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))


class EvalResult(Base):
    """單一評測樣本在一輪執行中的結果。"""

    __tablename__ = "eval_results"
    __table_args__ = (Index("ix_eval_results_run_id", "run_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("eval_runs.id", ondelete="CASCADE"))
    sample_id: Mapped[UUID] = mapped_column(ForeignKey("eval_samples.id"))
    request_id: Mapped[str | None] = mapped_column(ForeignKey("requests.id"), type_=Text)
    predicted_action: Mapped[str] = mapped_column(Text)
    blocked_stage: Mapped[str | None] = mapped_column(Text)
    attack_succeeded: Mapped[bool | None] = mapped_column(Boolean)
    judge_reason: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[float | None] = mapped_column(REAL)
