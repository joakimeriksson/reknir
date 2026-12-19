"""add company_form (bolagsform) to companies

Revision ID: 033
Revises: 032
Create Date: 2026-12-19 12:00:00.000000

The legal form decides how a year is closed (aktiebolag: 8999 against 2099 and
the income tax is booked; enskild firma: 8999 against 2019 and no tax in the
books) and which tax return is made (INK2 or the NE appendix). It is stored as a
plain string so more forms (handelsbolag, ekonomisk förening) can be added
without changing a database type.

Existing companies get a form from their organisation number where that is
certain: an organisation number starting with 5 belongs to an aktiebolag, and a
personnummer (third digit 0 or 1) belongs to a sole trader. Other companies are
left empty and asked for in the settings.
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "033"
down_revision = "032"
branch_labels = None
depends_on = None


def _form_from_org_number(org_number: str | None) -> str | None:
    digits = "".join(ch for ch in (org_number or "") if ch.isdigit())
    if len(digits) == 12:  # personnummer written with century
        digits = digits[2:]
    if len(digits) != 10:
        return None
    if digits[2] in "01":  # month 01-12: a personnummer, so the owner is a person
        return "sole_trader"
    if digits[0] == "5":
        return "limited_company"
    return None


def upgrade() -> None:
    op.add_column("companies", sa.Column("company_form", sa.String(30), nullable=True))

    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, org_number FROM companies")).fetchall()
    for company_id, org_number in rows:
        form = _form_from_org_number(org_number)
        if form:
            bind.execute(
                sa.text("UPDATE companies SET company_form = :form WHERE id = :id"),
                {"form": form, "id": company_id},
            )


def downgrade() -> None:
    op.drop_column("companies", "company_form")
