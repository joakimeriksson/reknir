"""documents linked to a fiscal year

Revision ID: 038
Revises: 037
Create Date: 2026-12-28 21:00:00.000000

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "038"
down_revision = "037"
branch_labels = None
depends_on = None

ROLES = ("ANNUAL_REPORT", "TAX_RETURN", "YEAR_END_STATEMENT", "MEETING_MINUTES")


def upgrade() -> None:
    op.execute("ALTER TYPE entitytype ADD VALUE IF NOT EXISTS 'FISCAL_YEAR'")
    for role in ROLES:
        op.execute(f"ALTER TYPE attachmentrole ADD VALUE IF NOT EXISTS '{role}'")


def downgrade() -> None:
    # PostgreSQL cannot remove enum values, but the older code cannot read rows that use them.
    # The files stay as unlinked attachments.
    op.execute("DELETE FROM attachment_links WHERE entity_type::text = 'FISCAL_YEAR'")
    roles = ", ".join(f"'{role}'" for role in ROLES)
    op.execute(f"UPDATE attachment_links SET role = 'SUPPORTING' WHERE role::text IN ({roles})")
