"""DLP 詞庫與熱更新偵測規則 ORM models。"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    REAL,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class KeywordDictionary(Base):
    """租戶自訂的關鍵字詞庫。"""

    __tablename__ = "keyword_dictionaries"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    name: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class Keyword(Base):
    """詞庫中的單一比對規則。"""

    __tablename__ = "keywords"
    __table_args__ = (
        CheckConstraint(
            "match_type IN ('exact','regex','fuzzy','pinyin')",
            name="match_type_allowed",
        ),
        CheckConstraint("severity BETWEEN 1 AND 4", name="severity_range"),
        UniqueConstraint("dictionary_id", "term", "match_type"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    dictionary_id: Mapped[UUID] = mapped_column(
        ForeignKey("keyword_dictionaries.id", ondelete="CASCADE")
    )
    term: Mapped[str] = mapped_column(Text)
    match_type: Mapped[str] = mapped_column(Text, server_default=text("'exact'"))
    severity: Mapped[int] = mapped_column(SmallInteger, server_default=text("2"))
    action: Mapped[str] = mapped_column(Text, server_default=text("'block'"))
    is_allowlist: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class DetectionRule(Base):
    """可熱更新的快速偵測規則。"""

    __tablename__ = "detection_rules"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    stage: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    pattern: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    score: Mapped[float] = mapped_column(REAL, server_default=text("0.5"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
