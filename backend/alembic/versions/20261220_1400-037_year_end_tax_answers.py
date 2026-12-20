"""year-end closing: extra tax adjustments, excluded accounts, pension base, kind of annual accounts

Revision ID: 037
Revises: 036
Create Date: 2026-12-20 14:00:00.000000

The amount typed for non-deductible costs and tax-free income is now added to
what the accounts show instead of replacing it, so the columns get a new name.
An old value meant a total and is dropped; it would be counted twice otherwise.
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "037"
down_revision = "036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE year_end_closings SET non_deductible_override = NULL, tax_free_override = NULL")
    op.alter_column("year_end_closings", "non_deductible_override", new_column_name="non_deductible_extra")
    op.alter_column("year_end_closings", "tax_free_override", new_column_name="tax_free_extra")
    op.add_column("year_end_closings", sa.Column("excluded_tax_accounts", sa.Text(), nullable=True))
    op.add_column("year_end_closings", sa.Column("pension_base_override", sa.Numeric(15, 2), nullable=True))
    op.add_column("year_end_closings", sa.Column("ne_simplified_accounts", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("year_end_closings", "ne_simplified_accounts")
    op.drop_column("year_end_closings", "pension_base_override")
    op.drop_column("year_end_closings", "excluded_tax_accounts")
    op.execute("UPDATE year_end_closings SET non_deductible_extra = NULL, tax_free_extra = NULL")
    op.alter_column("year_end_closings", "tax_free_extra", new_column_name="tax_free_override")
    op.alter_column("year_end_closings", "non_deductible_extra", new_column_name="non_deductible_override")
