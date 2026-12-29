"""service accounts: access level and last use of the API key

Revision ID: 039
Revises: 038
Create Date: 2026-12-28 22:00:00.000000

Existing service accounts keep the full access they have had so far.
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "039"
down_revision = "038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("access_level", sa.String(20), nullable=False, server_default="full"))
    op.add_column("users", sa.Column("api_key_last_used_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "api_key_last_used_at")
    op.drop_column("users", "access_level")
