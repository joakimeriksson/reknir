"""egenavgifter category for the NE appendix

Revision ID: 036
Revises: 035
Create Date: 2026-12-20 10:00:00.000000

The schablonavdrag for egenavgifter (NE R43) depends on the owner: 25, 20, 10 or
0 per cent. Empty means that Reknir's suggestion from the birth year is used.
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "036"
down_revision = "035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("year_end_closings", sa.Column("ne_contribution_category", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("year_end_closings", "ne_contribution_category")
