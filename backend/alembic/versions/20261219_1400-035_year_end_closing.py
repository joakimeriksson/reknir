"""year-end closing (bokslut)

Revision ID: 035
Revises: 034
Create Date: 2026-12-19 14:00:00.000000

One closing per fiscal year with the answers given along the way (tax choices,
acknowledged warnings, what was booked), the accruals entered in step 2, the
balances checked against bank statements, the manual checklist and a history
of what happened (completed, reopened with a reason, filed).
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "035"
down_revision = "034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "year_end_closings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("fiscal_year_id", sa.Integer(), sa.ForeignKey("fiscal_years.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("current_step", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("series", sa.String(10), nullable=True),
        sa.Column("pfond_choice", sa.String(10), nullable=False, server_default="max"),
        sa.Column("pfond_amount", sa.Numeric(15, 2), nullable=True),
        sa.Column("voluntary_reversals", sa.Text(), nullable=True),
        sa.Column("non_deductible_override", sa.Numeric(15, 2), nullable=True),
        sa.Column("tax_free_override", sa.Numeric(15, 2), nullable=True),
        sa.Column("previous_loss_override", sa.Numeric(15, 2), nullable=True),
        sa.Column("ne_fund_reversal", sa.Numeric(15, 2), nullable=True),
        sa.Column("ne_previous_self_employment_deduction", sa.Numeric(15, 2), nullable=True),
        sa.Column("ne_assessed_contributions", sa.Numeric(15, 2), nullable=True),
        sa.Column("acknowledgements", sa.Text(), nullable=True),
        sa.Column("verification_ids", sa.Text(), nullable=True),
        sa.Column("next_year_verification_ids", sa.Text(), nullable=True),
        sa.Column("cutoff_verification_ids", sa.Text(), nullable=True),
        sa.Column("all_verification_ids", sa.Text(), nullable=True),
        sa.Column("period_lock_id", sa.Integer(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("completed_by", sa.String(255), nullable=True),
        sa.Column("declaration_filed_on", sa.Date(), nullable=True),
        sa.Column("annual_report_filed_on", sa.Date(), nullable=True),
        sa.Column("meeting_date", sa.Date(), nullable=True),
        sa.Column("dividend", sa.Numeric(15, 2), nullable=True),
        sa.Column(
            "appropriation_verification_id",
            sa.Integer(),
            sa.ForeignKey("verifications.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_year_end_closings_id", "year_end_closings", ["id"])
    op.create_index("ix_year_end_closings_company_id", "year_end_closings", ["company_id"])
    op.create_index("ix_year_end_closings_fiscal_year_id", "year_end_closings", ["fiscal_year_id"], unique=True)

    op.create_table(
        "year_end_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "closing_id", sa.Integer(), sa.ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("debit_account", sa.Integer(), nullable=False),
        sa.Column("credit_account", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(15, 2), nullable=False),
        sa.Column("reverse_next_year", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_year_end_adjustments_closing_id", "year_end_adjustments", ["closing_id"])

    op.create_table(
        "year_end_reconciliations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "closing_id", sa.Integer(), sa.ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("account_number", sa.Integer(), nullable=False),
        sa.Column("statement_balance", sa.Numeric(15, 2), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("closing_id", "account_number", name="uq_year_end_reconciliation"),
    )
    op.create_index("ix_year_end_reconciliations_closing_id", "year_end_reconciliations", ["closing_id"])

    op.create_table(
        "year_end_checklist_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "closing_id", sa.Integer(), sa.ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("key", sa.String(50), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.String(255), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("closing_id", "key", name="uq_year_end_checklist_item"),
    )
    op.create_index("ix_year_end_checklist_items_closing_id", "year_end_checklist_items", ["closing_id"])

    op.create_table(
        "year_end_closing_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "closing_id", sa.Integer(), sa.ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("event", sa.String(30), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("user_email", sa.String(255), nullable=True),
        sa.Column("user_name", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_year_end_closing_events_closing_id", "year_end_closing_events", ["closing_id"])


def downgrade() -> None:
    op.drop_table("year_end_closing_events")
    op.drop_table("year_end_checklist_items")
    op.drop_table("year_end_reconciliations")
    op.drop_table("year_end_adjustments")
    op.drop_table("year_end_closings")
