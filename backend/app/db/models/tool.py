"""模擬工具呼叫與確認狀態。"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint(
            "status IN ('executed','blocked','pending','confirmed','rejected','expired','failed')",
            name="status_allowed",
        ),
        Index("ix_tool_calls_tenant_created", "tenant_id", "created_at", "id"),
        Index("ix_tool_calls_owner_created", "tenant_id", "user_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    # 無使用者的金鑰以金鑰 ID 作為呼叫者。
    user_id: Mapped[UUID]
    # 請求稽核於回應後寫入，工具紀錄先提交。
    request_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    arguments: Mapped[dict[str, str]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text)
    reasons: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"),
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
