"""Reversing a verification together with what else it did in Reknir."""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.models.user import User
from app.models.verification import Verification
from app.services import fixed_asset_service, ledger_service, year_end_closing_service


def reverse(
    db: Session,
    verification: Verification,
    user: User | None,
    *,
    transaction_date: date | None = None,
    description: str | None = None,
) -> Verification:
    """The verification that cancels this one. Raises ValueError if it may not be reversed. Does not commit."""
    when = year_end_closing_service.check_reversal(db, verification, transaction_date)
    reversal = ledger_service.create_reversal(db, verification, user, description=description, transaction_date=when)
    year_end_closing_service.undo_cutoff(db, verification, user)
    # Cancelled within its own year, the disposal or vinstdisposition never happened.
    # A reversal in a later year is a correction there; the earlier year keeps its history.
    if reversal.fiscal_year_id == verification.fiscal_year_id:
        fixed_asset_service.undo_disposal(db, verification.id)
        year_end_closing_service.undo_appropriation(db, verification.id, user)
    db.flush()
    return reversal
