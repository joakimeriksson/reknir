"""a switch for AI programs that sign in, off until an administrator turns it on

Revision ID: 042
Revises: 041
Create Date: 2026-12-29 16:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "042"
down_revision = "041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_settings",
        sa.Column("programs_may_sign_in", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("ai_settings", "programs_may_sign_in")
