"""新增工具呼叫與確認紀錄。"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "71f4d2a6c8e0"
down_revision = "9b4e2f731c60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tool_calls",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("arguments", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "reasons", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("result", postgresql.JSONB()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now(),
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('executed','blocked','pending','confirmed','rejected','expired','failed')",
            name=op.f("ck_tool_calls_status_allowed"),
        ),
    )
    op.create_index("ix_tool_calls_tenant_created", "tool_calls", ["tenant_id", "created_at", "id"])
    op.create_index(
        "ix_tool_calls_owner_created", "tool_calls", ["tenant_id", "user_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_table("tool_calls")
