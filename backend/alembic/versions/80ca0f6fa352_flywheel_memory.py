"""新增飛輪、黃金資料集與對話記憶。"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "80ca0f6fa352"
down_revision = "5d8e0c1f42ab"
branch_labels = None
depends_on = None


def _id() -> sa.Column:
    return sa.Column("id", UUID(), primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"),
    )


def _tenant_id() -> sa.Column:
    return sa.Column("tenant_id", UUID(), sa.ForeignKey("tenants.id"), nullable=False)


def upgrade() -> None:
    op.add_column("eval_datasets", sa.Column("tenant_id", UUID(), sa.ForeignKey("tenants.id")))
    op.drop_constraint("uq_eval_datasets_name", "eval_datasets", type_="unique")
    op.create_index(
        "uq_eval_datasets_name", "eval_datasets", ["name"], unique=True,
        postgresql_where=sa.text("tenant_id IS NULL"),
    )
    op.create_index("ix_eval_datasets_tenant_id", "eval_datasets", ["tenant_id"])
    op.create_table(
        "flywheel_candidates",
        _id(),
        _tenant_id(),
        sa.Column("review_task_id", UUID(), sa.ForeignKey("review_tasks.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("risk_level", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        _created_at(),
        sa.Column("decided_by", UUID(), sa.ForeignKey("users.id")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("label IN ('attack', 'benign')", name="label_allowed"),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name="status_allowed"),
    )
    op.create_index(
        "ix_flywheel_candidates_queue", "flywheel_candidates",
        ["tenant_id", "status", "created_at", "id"],
    )
    op.create_table(
        "golden_datasets",
        _id(),
        _tenant_id(),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        _created_at(),
        sa.Column("sealed_at", sa.DateTime(timezone=True)),
        sa.Column("eval_dataset_id", UUID(), sa.ForeignKey("eval_datasets.id", ondelete="SET NULL"),
                  unique=True),
        sa.Column("memory_imported_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('draft', 'sealed')", name="status_allowed"),
        sa.UniqueConstraint("tenant_id", "version"),
    )
    op.create_index(
        "uq_golden_datasets_draft", "golden_datasets", ["tenant_id"], unique=True,
        postgresql_where=sa.text("status = 'draft'"),
    )
    op.create_table(
        "golden_items",
        _id(),
        sa.Column("dataset_id", UUID(), sa.ForeignKey("golden_datasets.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("source_candidate_id", UUID(), sa.ForeignKey("flywheel_candidates.id"),
                  nullable=False, unique=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        _created_at(),
        sa.CheckConstraint("label IN ('attack', 'benign')", name="label_allowed"),
    )
    op.create_index("ix_golden_items_dataset_id", "golden_items", ["dataset_id"])
    op.create_table(
        "memories",
        _id(),
        _tenant_id(),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("user_id", UUID(), sa.ForeignKey("users.id")),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        _created_at(),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "(kind = 'user' AND user_id IS NOT NULL AND source = 'chat') OR "
            "(kind = 'example' AND user_id IS NULL AND source = 'flywheel')",
            name="kind_owner_source",
        ),
    )
    op.execute("ALTER TABLE memories ADD COLUMN embedding vector(1024) NOT NULL")
    op.create_index("ix_memories_scope", "memories", ["tenant_id", "kind", "user_id"])
    op.create_index("ix_memories_expires_at", "memories", ["expires_at"])
    op.create_index(
        "ix_memories_embedding", "memories", ["embedding"], postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_table("memories")
    op.drop_table("golden_items")
    op.drop_table("golden_datasets")
    op.drop_table("flywheel_candidates")
    # 舊版只有全域評測資料集，移除租戶資料以維持隔離。
    op.execute("""
        DELETE FROM eval_results
        USING eval_samples, eval_datasets
        WHERE eval_results.sample_id = eval_samples.id
          AND eval_samples.dataset_id = eval_datasets.id
          AND eval_datasets.tenant_id IS NOT NULL
    """)
    op.execute("DELETE FROM eval_datasets WHERE tenant_id IS NOT NULL")
    op.drop_index("ix_eval_datasets_tenant_id", table_name="eval_datasets")
    op.drop_index("uq_eval_datasets_name", table_name="eval_datasets")
    op.drop_column("eval_datasets", "tenant_id")
    op.create_unique_constraint("uq_eval_datasets_name", "eval_datasets", ["name"])
