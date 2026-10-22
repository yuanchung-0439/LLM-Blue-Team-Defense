"""請求、防禦結果、安全事件與稽核 ORM models。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    REAL,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Request(Base):
    """經過閘道的請求摘要；不保存原始個資。"""

    __tablename__ = "requests"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('allow','sanitize','flag','block')",
            name="decision_allowed",
        ),
        Index("ix_requests_tenant_id_created_at", "tenant_id", text("created_at DESC")),
        Index("ix_requests_decision_created_at", "decision", text("created_at DESC")),
        Index("ix_requests_user_id_created_at", "user_id", text("created_at DESC")),
        Index("ix_requests_session_id", "session_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    api_key_id: Mapped[UUID | None] = mapped_column(ForeignKey("api_keys.id"))
    session_id: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    policy_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("policy_versions.id"))
    input_redacted: Mapped[str | None] = mapped_column(Text)
    input_hash: Mapped[str] = mapped_column(Text)
    output_redacted: Mapped[str | None] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(Text)
    blocked_stage: Mapped[str | None] = mapped_column(Text)
    attack_category: Mapped[str | None] = mapped_column(Text)
    risk_score: Mapped[float | None] = mapped_column(REAL)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    latency_guard_ms: Mapped[int | None] = mapped_column(Integer)
    latency_llm_ms: Mapped[int | None] = mapped_column(Integer)
    latency_total_ms: Mapped[int | None] = mapped_column(Integer)
    client_ip: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class GuardResult(Base):
    """單一 Guard 的結構化執行結果。"""

    __tablename__ = "guard_results"
    __table_args__ = (
        CheckConstraint(
            "direction IN ('input','output','retrieval','tool','memory')",
            name="direction_allowed",
        ),
        Index("ix_guard_results_request_id", "request_id"),
        Index(
            "ix_guard_results_guard_action_created_at",
            "guard",
            "action",
            text("created_at DESC"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(
        ForeignKey("requests.id", ondelete="CASCADE"), type_=Text
    )
    stage: Mapped[str] = mapped_column(Text)
    guard: Mapped[str] = mapped_column(Text)
    direction: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(REAL)
    reasons: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    findings: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    latency_ms: Mapped[float] = mapped_column(REAL)
    error: Mapped[str | None] = mapped_column(Text)
    seq: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class SecurityEvent(Base):
    """需追蹤或人工複核的安全事件。"""

    __tablename__ = "security_events"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('low','medium','high','critical')",
            name="severity_allowed",
        ),
        CheckConstraint(
            "status IN ('open','reviewed','ignored')",
            name="status_allowed",
        ),
        Index(
            "ix_security_events_status_severity_created_at",
            "status",
            "severity",
            text("created_at DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    request_id: Mapped[str] = mapped_column(
        ForeignKey("requests.id", ondelete="CASCADE"), type_=Text
    )
    severity: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class Review(Base):
    """分析人員對安全事件的複核紀錄。"""

    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint(
            "verdict IN ('true_positive','false_positive','ignore')",
            name="verdict_allowed",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    event_id: Mapped[UUID] = mapped_column(ForeignKey("security_events.id"), unique=True)
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    verdict: Mapped[str] = mapped_column(Text)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class AuditLog(Base):
    """管理操作的不可變稽核紀錄。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
