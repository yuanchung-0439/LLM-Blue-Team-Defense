"""新增人工審查任務。"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision = "3c6a8ee22fb1"
down_revision = "258acaaaf375"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_tasks",
        sa.Column("id", UUID(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("request_id", sa.Text(), sa.ForeignKey("requests.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("tenant_id", UUID(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", UUID(), sa.ForeignKey("users.id")),
        sa.Column("risk_level", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("reasons", JSONB(), nullable=False),
        sa.Column("triggered", JSONB(), nullable=False),
        sa.Column("user_message", sa.Text(), nullable=False),
        sa.Column("draft_reply", sa.Text()),
        sa.Column("suggested_action", sa.Text(), nullable=False),
        sa.Column("final_reply", sa.Text()),
        sa.Column("reviewer_id", UUID(), sa.ForeignKey("users.id")),
        sa.Column("comment", sa.Text()),
        sa.Column("reused_from", UUID(), sa.ForeignKey("review_tasks.id", ondelete="SET NULL")),
        sa.Column("question_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("risk_level IN ('low', 'medium', 'high')", name="ck_review_tasks_risk"),
        sa.CheckConstraint("mode IN ('post', 'hold')", name="ck_review_tasks_mode"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'edited', 'rejected', 'reused')",
            name="ck_review_tasks_status",
        ),
    )
    op.execute("ALTER TABLE review_tasks ADD COLUMN embedding vector(1024)")
    op.create_index("ix_review_tasks_queue", "review_tasks",
                    ["tenant_id", "status", "risk_level", "created_at"])
    op.create_index("ix_review_tasks_hash", "review_tasks", ["tenant_id", "question_hash"])
    op.create_index("ix_review_tasks_embedding", "review_tasks", ["embedding"],
                    postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"})


def downgrade() -> None:
    op.drop_table("review_tasks")
