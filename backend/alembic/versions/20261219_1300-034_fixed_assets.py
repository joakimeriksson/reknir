"""fixed asset register (anläggningsregister)

Revision ID: 034
Revises: 033
Create Date: 2026-12-19 13:00:00.000000

fixed_assets holds every asset that is depreciated over several years;
fixed_asset_depreciations records the depreciation booked for an asset in a
fiscal year (by the year-end closing or a disposal), so the register can be
reconciled with the accounts 12xx / 12x9.
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "034"
down_revision = "033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fixed_assets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("asset_account", sa.Integer(), nullable=False),
        sa.Column("accumulated_account", sa.Integer(), nullable=False),
        sa.Column("expense_account", sa.Integer(), nullable=False),
        sa.Column("acquisition_date", sa.Date(), nullable=False),
        sa.Column("acquisition_cost", sa.Numeric(15, 2), nullable=False),
        sa.Column("residual_value", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("useful_life_months", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("opening_accumulated_depreciation", sa.Numeric(15, 2), nullable=False, server_default="0"),
        sa.Column("opening_accumulated_as_of", sa.Date(), nullable=True),
        sa.Column(
            "purchase_verification_id",
            sa.Integer(),
            sa.ForeignKey("verifications.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("disposed_date", sa.Date(), nullable=True),
        sa.Column("disposal_amount", sa.Numeric(15, 2), nullable=True),
        sa.Column(
            "disposal_verification_id",
            sa.Integer(),
            sa.ForeignKey("verifications.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_fixed_assets_id", "fixed_assets", ["id"])
    op.create_index("ix_fixed_assets_company_id", "fixed_assets", ["company_id"])

    op.create_table(
        "fixed_asset_depreciations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("asset_id", sa.Integer(), sa.ForeignKey("fixed_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fiscal_year_id", sa.Integer(), sa.ForeignKey("fiscal_years.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Numeric(15, 2), nullable=False),
        sa.Column(
            "verification_id", sa.Integer(), sa.ForeignKey("verifications.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("asset_id", "fiscal_year_id", name="uq_fixed_asset_depreciation_year"),
    )
    op.create_index("ix_fixed_asset_depreciations_asset_id", "fixed_asset_depreciations", ["asset_id"])


def downgrade() -> None:
    op.drop_table("fixed_asset_depreciations")
    op.drop_table("fixed_assets")
