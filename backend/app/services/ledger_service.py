"""Ledger rules: sequential numbering per fiscal year, period locks, reversals, gaps."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import desc, inspect, or_
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.company import Company
from app.models.compliance import PeriodLock, VerificationGapExplanation
from app.models.fiscal_year import FiscalYear
from app.models.user import User
from app.models.verification import TransactionLine, Verification


class BookingError(ValueError):
    """Something must be corrected before this can be booked. The text is shown to the user."""


class PeriodLockedError(Exception):
    """A transaction date falls in a locked period."""

    def __init__(self, transaction_date: date, locked_through: date):
        self.transaction_date = transaction_date
        self.locked_through = locked_through
        super().__init__(
            f"Perioden är låst t.o.m. {locked_through.isoformat()}; "
            f"transaktionsdatum {transaction_date.isoformat()} kan inte bokföras. "
            "Boka rättelsen på ett datum i en öppen period."
        )


class VerificationImmutableError(Exception):
    """Posted verifications are not edited; they are reversed."""


# ---------------------------------------------------------------------------
# numbering
# ---------------------------------------------------------------------------


def lock_books(db: Session, company_id: int) -> None:
    """Wait for anyone else who is booking in the company, and keep the next one waiting until this is saved.

    Two at the same time would otherwise take the same number, and the one who saves
    last would overwrite the account balances of the other.
    """
    # FOR NO KEY UPDATE: others can still save what only refers to the company, such as a receipt
    db.query(Company.id).filter(Company.id == company_id).with_for_update(key_share=True).first()
    # Balances read before the wait may be old. Those changed here are not, they are from this transaction
    for record in list(db.identity_map.values()):
        if isinstance(record, Account) and not inspect(record).modified:
            db.expire(record)


def next_verification_number(db: Session, company_id: int, series: str, fiscal_year_id: int) -> int:
    """The number for a verification that is booked now. Nobody else gets it, see lock_books."""
    lock_books(db, company_id)
    return upcoming_verification_number(db, company_id, series, fiscal_year_id)


def upcoming_verification_number(db: Session, company_id: int, series: str, fiscal_year_id: int) -> int:
    """Next number in ``series`` within one fiscal year (numbering restarts every year). Only to show."""
    last = (
        db.query(Verification.verification_number)
        .filter(
            Verification.company_id == company_id,
            Verification.series == series,
            Verification.fiscal_year_id == fiscal_year_id,
        )
        .order_by(desc(Verification.verification_number))
        .first()
    )
    return (last[0] + 1) if last else 1


# ---------------------------------------------------------------------------
# period locks
# ---------------------------------------------------------------------------


def locked_through(db: Session, company_id: int) -> date | None:
    newest = db.query(PeriodLock).filter(PeriodLock.company_id == company_id).order_by(PeriodLock.id.desc()).first()
    return newest.locked_through if newest else None


def first_open_day(db: Session, company_id: int, day: date) -> date:
    """``day``, or the day after the period lock if ``day`` is locked."""
    through = locked_through(db, company_id)
    return day if through is None or day > through else through + timedelta(days=1)


def is_fiscal_year_boundary(db: Session, company_id: int, day: date) -> bool:
    """True if ``day`` is the first or the last day of one of the company's fiscal years."""
    return (
        db.query(FiscalYear.id)
        .filter(
            FiscalYear.company_id == company_id,
            or_(FiscalYear.start_date == day, FiscalYear.end_date == day),
        )
        .first()
        is not None
    )


def assert_period_open(db: Session, company_id: int, transaction_date: date, *, year_end: bool = False) -> None:
    """Raise PeriodLockedError if ``transaction_date`` is in a locked period or a closed year.

    ``year_end``: the entry is part of a year-end closing (bokslutspost): dated the
    last day of a fiscal year, or its reversal on the first day of the next. The
    lock protects declared VAT periods, and these entries never touch VAT, so the
    lock does not stop them on those two days. The closing itself makes sure the
    year is not closed. Entries that do touch VAT (the cash method's unpaid
    invoices) are posted without ``year_end`` and must be made before the last
    VAT period is declared.
    """
    # A closed year takes no entries, also when it was closed without a period lock
    # (marked as closed in another program, imported, or closed by hand)
    closed = (
        db.query(FiscalYear)
        .filter(
            FiscalYear.company_id == company_id,
            FiscalYear.start_date <= transaction_date,
            FiscalYear.end_date >= transaction_date,
            FiscalYear.is_closed.is_(True),
        )
        .first()
    )
    if closed is not None:
        raise PeriodLockedError(transaction_date, closed.end_date)
    through = locked_through(db, company_id)
    if through is None or transaction_date > through:
        return
    if year_end and is_fiscal_year_boundary(db, company_id, transaction_date):
        return
    raise PeriodLockedError(transaction_date, through)


def lock_period(db: Session, company_id: int, through: date, user: User | None, note: str | None = None) -> PeriodLock:
    """Lock the books through ``through`` and mark every verification up to it as locked.

    This only moves the lock forward; see move_lock_back for the other way.
    """
    current = locked_through(db, company_id)
    if current is not None and through < current:
        raise ValueError(f"Perioden är redan låst t.o.m. {current.isoformat()}; låsningen kan bara flyttas framåt.")
    lock = PeriodLock(
        company_id=company_id,
        locked_through=through,
        note=note,
        created_by=user.id if user else None,
        created_at=datetime.utcnow(),
    )
    db.add(lock)
    db.query(Verification).filter(
        Verification.company_id == company_id,
        Verification.transaction_date <= through,
        Verification.locked.is_(False),
    ).update({"locked": True}, synchronize_session=False)
    db.flush()
    return lock


def move_lock_back(db: Session, company_id: int, through: date, user: User | None, reason: str) -> PeriodLock:
    """Open the books after ``through`` again, for a correction that must be dated there.

    A new row with the reason, so the history shows both the lock and that it was moved.
    Closed years stay closed, and so do their verifications.
    """
    current = locked_through(db, company_id)
    if current is None:
        raise ValueError("Ingen period är låst")
    if through >= current:
        raise ValueError(f"Perioden är låst t.o.m. {current.isoformat()}. Välj ett tidigare datum.")
    if not reason.strip():
        raise ValueError("Skriv varför låset flyttas bakåt")
    lock = PeriodLock(
        company_id=company_id,
        locked_through=through,
        note=f"Flyttat bakåt från {current.isoformat()}: {reason.strip()}",
        created_by=user.id if user else None,
        created_at=datetime.utcnow(),
    )
    db.add(lock)
    closed_years = db.query(FiscalYear.id).filter(FiscalYear.company_id == company_id, FiscalYear.is_closed.is_(True))
    db.query(Verification).filter(
        Verification.company_id == company_id,
        Verification.transaction_date > through,
        or_(Verification.fiscal_year_id.is_(None), Verification.fiscal_year_id.not_in(closed_years)),
        Verification.locked.is_(True),
    ).update({"locked": False}, synchronize_session=False)
    db.flush()
    return lock


# ---------------------------------------------------------------------------
# posting from code
# ---------------------------------------------------------------------------

CENT = Decimal("0.01")


@dataclass
class PostingLine:
    """One line of a verification booked from code, addressed by account number."""

    account_number: int
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    description: str | None = None

    @classmethod
    def signed(cls, account_number: int, amount: Decimal, description: str | None = None) -> PostingLine:
        """Positive amount = debit, negative = credit."""
        amount = Decimal(amount)
        if amount >= 0:
            return cls(account_number, debit=amount, description=description)
        return cls(account_number, credit=-amount, description=description)


def post_verification(
    db: Session,
    *,
    company_id: int,
    fiscal_year: FiscalYear,
    series: str,
    transaction_date: date,
    description: str,
    lines: list[PostingLine],
    year_end: bool = False,
) -> Verification:
    """Book a balanced verification: numbered next in its series within the fiscal
    year, accounts created from BAS when missing, account balances updated.

    Lines with nothing on them are left out. Raises ValueError when the date is
    outside the fiscal year, the year is closed or the lines do not balance.
    """
    if not (fiscal_year.start_date <= transaction_date <= fiscal_year.end_date):
        raise ValueError(f"{transaction_date.isoformat()} ligger utanför räkenskapsåret {fiscal_year.label}")
    if fiscal_year.is_closed:
        raise ValueError(f"Räkenskapsåret {fiscal_year.label} är stängt")

    cleaned: list[PostingLine] = []
    for line in lines:
        debit = Decimal(line.debit).quantize(CENT)
        credit = Decimal(line.credit).quantize(CENT)
        if debit < 0 or credit < 0:
            raise ValueError("Belopp på en verifikationsrad kan inte vara negativa")
        if debit == 0 and credit == 0:
            continue
        cleaned.append(PostingLine(line.account_number, debit, credit, line.description))
    if not cleaned:
        raise ValueError("Verifikationen saknar belopp")
    total_debit = sum((line.debit for line in cleaned), Decimal("0"))
    total_credit = sum((line.credit for line in cleaned), Decimal("0"))
    if total_debit != total_credit:
        raise ValueError(f"Verifikationen balanserar inte: debet {total_debit}, kredit {total_credit}")

    assert_period_open(db, company_id, transaction_date, year_end=year_end)

    from app.services import account_service

    verification = Verification(
        company_id=company_id,
        fiscal_year_id=fiscal_year.id,
        verification_number=next_verification_number(db, company_id, series, fiscal_year.id),
        series=series,
        transaction_date=transaction_date,
        registration_date=date.today(),
        description=description,
    )
    db.add(verification)
    db.flush()
    for line in cleaned:
        account = account_service.ensure_account(db, company_id, fiscal_year.id, line.account_number)
        db.add(
            TransactionLine(
                verification_id=verification.id,
                account_id=account.id,
                debit=line.debit,
                credit=line.credit,
                description=line.description,
            )
        )
        account.current_balance = Decimal(account.current_balance or 0) + line.debit - line.credit
    db.flush()
    return verification


# ---------------------------------------------------------------------------
# reversals (ändringsverifikation)
# ---------------------------------------------------------------------------


def create_reversal(
    db: Session,
    original: Verification,
    user: User | None,
    *,
    description: str | None = None,
    transaction_date: date | None = None,
    year_end: bool = False,
) -> Verification:
    """Create the verification that cancels ``original``: same accounts, debit and credit swapped.

    The reversal is posted in the fiscal year of its own transaction date (default:
    today, or the original date if that period is still open), numbered next in
    the original's series, and both verifications point at each other.
    ``year_end`` is for reversing a year-end entry (see assert_period_open).
    """
    if original.reversed_by_verification_id is not None:
        raise ValueError(f"{original.series}{original.verification_number} är redan rättad")
    when = transaction_date or date.today()
    assert_period_open(db, original.company_id, when, year_end=year_end)
    fiscal_year = (
        db.query(FiscalYear)
        .filter(
            FiscalYear.company_id == original.company_id, FiscalYear.start_date <= when, FiscalYear.end_date >= when
        )
        .first()
    )
    if fiscal_year is None:
        raise ValueError(f"Inget räkenskapsår täcker {when.isoformat()}")
    if fiscal_year.is_closed:
        raise ValueError(f"Räkenskapsåret {fiscal_year.label} är stängt")

    reversal = Verification(
        company_id=original.company_id,
        fiscal_year_id=fiscal_year.id,
        verification_number=next_verification_number(db, original.company_id, original.series, fiscal_year.id),
        series=original.series,
        transaction_date=when,
        registration_date=date.today(),
        description=description
        or f"Rättelse av {original.series}{original.verification_number}: {original.description}",
        reverses_verification_id=original.id,
    )
    db.add(reversal)
    db.flush()

    for line in original.transaction_lines:
        # Same account in the reversal's fiscal year (accounts are per year)
        account = db.query(Account).filter(Account.id == line.account_id).first()
        if account.fiscal_year_id != fiscal_year.id:
            account = (
                db.query(Account)
                .filter(
                    Account.company_id == original.company_id,
                    Account.fiscal_year_id == fiscal_year.id,
                    Account.account_number == account.account_number,
                )
                .first()
            )
            if account is None:
                raise ValueError(f"Konto {line.account.account_number} saknas i räkenskapsåret {fiscal_year.label}")
        db.add(
            TransactionLine(
                verification_id=reversal.id,
                account_id=account.id,
                debit=line.credit,
                credit=line.debit,
                description=line.description,
            )
        )
        account.current_balance += Decimal(line.credit) - Decimal(line.debit)

    original.reversed_by_verification_id = reversal.id
    db.flush()
    return reversal


# ---------------------------------------------------------------------------
# gaps
# ---------------------------------------------------------------------------


def find_gaps(db: Session, company_id: int, fiscal_year_id: int) -> list[dict]:
    """Missing numbers per series in a fiscal year, with any recorded explanation."""
    rows = (
        db.query(Verification.series, Verification.verification_number)
        .filter(Verification.company_id == company_id, Verification.fiscal_year_id == fiscal_year_id)
        .all()
    )
    by_series: dict[str, set[int]] = {}
    for series, number in rows:
        by_series.setdefault(series, set()).add(number)
    explanations = {
        (e.series, e.verification_number): e.explanation
        for e in db.query(VerificationGapExplanation).filter(
            VerificationGapExplanation.company_id == company_id,
            VerificationGapExplanation.fiscal_year_id == fiscal_year_id,
        )
    }
    gaps = []
    for series, numbers in sorted(by_series.items()):
        for missing in range(1, max(numbers) + 1):
            if missing not in numbers:
                gaps.append(
                    {
                        "series": series,
                        "verification_number": missing,
                        "explanation": explanations.get((series, missing)),
                    }
                )
    return gaps
