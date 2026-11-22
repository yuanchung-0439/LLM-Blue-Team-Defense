"""知識庫文件與供檢索的遮罩分塊。"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models.review import ReviewVector


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("source IN ('manual','upload','seed')", name="source_allowed"),
        CheckConstraint("status IN ('processing','ready','quarantined','failed')",
                        name="status_allowed"),
        CheckConstraint("trust_score BETWEEN 0 AND 1", name="trust_range"),
        Index("ix_documents_tenant_created", "tenant_id", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    filename: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="processing")
    trust_score: Mapped[float] = mapped_column(Float, server_default="0")
    chunk_count: Mapped[int] = mapped_column(Integer, server_default="0")
    flagged_chunks: Mapped[int] = mapped_column(Integer, server_default="0")
    acl_roles: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    tags: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    created_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"),
    )
    released_by: Mapped[str | None] = mapped_column(Text)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "index"),
        CheckConstraint("injection_score BETWEEN 0 AND 1", name="injection_range"),
        Index(
            "ix_document_chunks_embedding", "embedding", postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    injection_score: Mapped[float] = mapped_column(Float, server_default="0")
    flagged: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    pii_masked: Mapped[int] = mapped_column(Integer, server_default="0")
    spans: Mapped[list[dict[str, str | int]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"),
    )
    embedding: Mapped[list[float] | None] = mapped_column(ReviewVector(), deferred=True)
