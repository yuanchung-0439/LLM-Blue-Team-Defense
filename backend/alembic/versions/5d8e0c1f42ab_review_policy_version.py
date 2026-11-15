"""記錄建立審查任務時的策略版本。"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "5d8e0c1f42ab"
down_revision = "3c6a8ee22fb1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("review_tasks", sa.Column("policy_version_id", UUID(), nullable=True))
    op.create_foreign_key(
        "fk_review_tasks_policy_version_id", "review_tasks", "policy_versions",
        ["policy_version_id"], ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_review_tasks_policy_version_id", "review_tasks", type_="foreignkey")
    op.drop_column("review_tasks", "policy_version_id")
