"""新增 API 金鑰用途說明。"""

import sqlalchemy as sa

from alembic import op

revision = "b6ea3ec7d580"
down_revision = "71f4d2a6c8e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("name", sa.String(80), nullable=True))


def downgrade() -> None:
    op.drop_column("api_keys", "name")
