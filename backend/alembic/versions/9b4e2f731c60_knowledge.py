"""新增知識庫文件與分塊。"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op
from app.db.models.review import ReviewVector

revision = "9b4e2f731c60"
down_revision = "80ca0f6fa352"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text()),
        sa.Column("status", sa.Text(), server_default="processing", nullable=False),
        sa.Column("trust_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("flagged_chunks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("acl_roles", JSONB(none_as_null=True)),
        sa.Column("tags", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("created_by", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("released_by", sa.Text()),
        sa.Column("released_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.Text()),
        sa.CheckConstraint("source IN ('manual','upload','seed')", name="source_allowed"),
        sa.CheckConstraint("status IN ('processing','ready','quarantined','failed')",
                           name="status_allowed"),
        sa.CheckConstraint("trust_score BETWEEN 0 AND 1", name="trust_range"),
    )
    op.create_index("ix_documents_tenant_created", "documents", ["tenant_id", "created_at", "id"])
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("document_id", sa.Uuid(), sa.ForeignKey("documents.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("injection_score", sa.Float(), server_default="0", nullable=False),
        sa.Column("flagged", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("pii_masked", sa.Integer(), server_default="0", nullable=False),
        sa.Column("spans", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("embedding", ReviewVector()),
        sa.UniqueConstraint("document_id", "index"),
        sa.CheckConstraint("injection_score BETWEEN 0 AND 1", name="injection_range"),
    )
    op.create_index(
        "ix_document_chunks_embedding", "document_chunks", ["embedding"],
        postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_table("document_chunks")
    op.drop_table("documents")
