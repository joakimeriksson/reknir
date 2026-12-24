"""Fiscal years: the chart of accounts for a new year, and opening balances.

Accounts are kept per fiscal year. A new year gets a copy of the previous year's
chart, and its opening balances (ingående balans, IB) must equal the previous
year's closing balances (utgående balans, UB) for every balance-sheet account
(class 1-2): Bokföringslagen requires the continuity. Result accounts (class 3-8)
start at zero.

The closing balance of an account is its opening balance plus everything
posted on it, so a year can be carried forward again after a late correction.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.fiscal_year import FiscalYear
from app.models.verification import TransactionLine

ZERO = Decimal("0.00")


def is_balance_account(account_number: int) -> bool:
    return account_number < 3000


def previous_fiscal_year(db: Session, fiscal_year: FiscalYear) -> FiscalYear | None:
    return (
        db.query(FiscalYear)
        .filter(FiscalYear.company_id == fiscal_year.company_id, FiscalYear.end_date < fiscal_year.start_date)
        .order_by(FiscalYear.end_date.desc())
        .first()
    )


def next_fiscal_year(db: Session, fiscal_year: FiscalYear) -> FiscalYear | None:
    return (
        db.query(FiscalYear)
        .filter(FiscalYear.company_id == fiscal_year.company_id, FiscalYear.start_date > fiscal_year.end_date)
        .order_by(FiscalYear.start_date)
        .first()
    )


def following_fiscal_year(db: Session, fiscal_year: FiscalYear) -> FiscalYear | None:
    """The year that starts the day after ``fiscal_year`` ends. A later year with a gap
    before it is not the following one: the closing creates the year in between."""
    year = next_fiscal_year(db, fiscal_year)
    return year if year is not None and year.start_date == fiscal_year.end_date + timedelta(days=1) else None


# ---------------------------------------------------------------------------
# balances
# ---------------------------------------------------------------------------


def posted_totals(db: Session, fiscal_year: FiscalYear) -> dict[int, Decimal]:
    """Debit minus credit posted per account (by account id) in the fiscal year."""
    rows = (
        db.query(TransactionLine.account_id, func.sum(TransactionLine.debit - TransactionLine.credit))
        .join(Account, Account.id == TransactionLine.account_id)
        .filter(Account.fiscal_year_id == fiscal_year.id)
        .group_by(TransactionLine.account_id)
        .all()
    )
    return {account_id: Decimal(total or 0) for account_id, total in rows}


def closing_balances(db: Session, fiscal_year: FiscalYear) -> dict[int, Decimal]:
    """UB per account number: opening balance plus everything posted in the year."""
    totals = posted_totals(db, fiscal_year)
    accounts = db.query(Account).filter(Account.fiscal_year_id == fiscal_year.id).all()
    return {
        a.account_number: (Decimal(a.opening_balance or 0) + totals.get(a.id, ZERO)).quantize(Decimal("0.01"))
        for a in accounts
    }


def opening_balance_differences(db: Session, previous: FiscalYear, fiscal_year: FiscalYear) -> list[dict]:
    """Accounts whose IB in ``fiscal_year`` does not match the UB in ``previous``.

    For balance-sheet accounts the IB must equal last year's UB; result accounts
    must start at zero.
    """
    ub = closing_balances(db, previous)
    current = {a.account_number: a for a in db.query(Account).filter(Account.fiscal_year_id == fiscal_year.id)}
    differences = []
    for number in sorted(set(ub) | set(current)):
        account = current.get(number)
        opening = Decimal(account.opening_balance or 0).quantize(Decimal("0.01")) if account else ZERO
        expected = ub.get(number, ZERO) if is_balance_account(number) else ZERO
        if opening != expected:
            differences.append(
                {
                    "account_number": number,
                    "name": account.name if account else None,
                    "opening_balance": opening,
                    "expected": expected,
                    "difference": expected - opening,
                }
            )
    return differences


def carry_opening_balances(db: Session, previous: FiscalYear, fiscal_year: FiscalYear) -> dict:
    """Set every IB in ``fiscal_year`` from the UB in ``previous``.

    Balance-sheet accounts get last year's UB (accounts missing in the new year
    are created as copies), result accounts get zero. The current balance moves
    with the IB, so what has already been posted in the new year stays.
    """
    if previous.company_id != fiscal_year.company_id:
        raise ValueError("Räkenskapsåren tillhör olika företag")
    if previous.end_date >= fiscal_year.start_date:
        raise ValueError("Ingående balanser kan bara föras från ett tidigare räkenskapsår")

    ub = closing_balances(db, previous)
    previous_accounts = {a.account_number: a for a in db.query(Account).filter(Account.fiscal_year_id == previous.id)}
    current = {a.account_number: a for a in db.query(Account).filter(Account.fiscal_year_id == fiscal_year.id)}

    updated, created = [], []
    for number in sorted(set(ub) | set(current)):
        expected = ub.get(number, ZERO) if is_balance_account(number) else ZERO
        account = current.get(number)
        if account is None:
            if expected == ZERO:
                continue
            source = previous_accounts[number]
            account = _copy_account(source, fiscal_year)
            account.opening_balance = ZERO
            account.current_balance = ZERO
            db.add(account)
            created.append(number)
        opening = Decimal(account.opening_balance or 0)
        if opening != expected:
            account.opening_balance = expected
            account.current_balance = Decimal(account.current_balance or 0) + (expected - opening)
            if number not in created:
                updated.append(number)
    db.flush()
    return {
        "source_fiscal_year_id": previous.id,
        "source_fiscal_year_label": previous.label,
        "target_fiscal_year_id": fiscal_year.id,
        "target_fiscal_year_label": fiscal_year.label,
        "accounts_updated": updated,
        "accounts_created": created,
    }


def carry_problem(db: Session, previous: FiscalYear) -> str | None:
    """Why the closing balances of ``previous`` cannot be used as opening balances."""
    ub = closing_balances(db, previous)
    if not ub:
        return (
            f"{previous.label} har inga konton, så de ingående balanserna skulle bli noll. "
            f"Importera bokföringen för {previous.label}, eller ta bort det året."
        )
    total = sum((v for n, v in ub.items() if is_balance_account(n)), ZERO)
    if previous.is_closed and abs(total) >= 1:  # less than that is öre from rounding
        return (
            f"Balansräkningen för {previous.label} går inte ihop ({total:.2f} kr). Oftast är årets resultat inte bokfört "
            f"där (8999 mot 2099 eller 2019). Öppna {previous.label} och bokför det först."
        )
    return None


# ---------------------------------------------------------------------------
# chart of accounts
# ---------------------------------------------------------------------------


def _copy_account(source: Account, fiscal_year: FiscalYear) -> Account:
    return Account(
        company_id=fiscal_year.company_id,
        fiscal_year_id=fiscal_year.id,
        account_number=source.account_number,
        name=source.name,
        description=source.description,
        account_type=source.account_type,
        sru_code=source.sru_code,
        opening_balance=ZERO,
        current_balance=ZERO,
        active=source.active,
        is_bas_account=source.is_bas_account,
    )


def copy_chart_of_accounts(db: Session, target: FiscalYear, source: FiscalYear | None = None) -> dict:
    """Copy the chart of accounts from ``source`` (default: the previous year) to ``target``.

    The target must have no accounts yet. Balance-sheet accounts get the source
    year's UB as opening balance; result accounts start at zero.
    """
    existing = db.query(Account).filter(Account.fiscal_year_id == target.id).count()
    if existing:
        raise ValueError(f"Räkenskapsåret har redan {existing} konton. Kontoplanen kan bara kopieras till ett tomt år.")
    if source is None:
        source = previous_fiscal_year(db, target)
        if source is None:
            raise LookupError("Det finns inget tidigare räkenskapsår att kopiera från")
    if source.company_id != target.company_id:
        raise ValueError("Räkenskapsåren tillhör olika företag")

    source_accounts = (
        db.query(Account).filter(Account.fiscal_year_id == source.id).order_by(Account.account_number).all()
    )
    if not source_accounts:
        raise ValueError(f"Räkenskapsåret {source.label} har inga konton att kopiera")

    for source_account in source_accounts:
        db.add(_copy_account(source_account, target))
    db.flush()

    if source.end_date < target.start_date:
        carry_opening_balances(db, source, target)

    return {
        "message": f"Kopierade {len(source_accounts)} konton från {source.label} till {target.label}",
        "source_fiscal_year_id": source.id,
        "source_fiscal_year_label": source.label,
        "target_fiscal_year_id": target.id,
        "target_fiscal_year_label": target.label,
        "accounts_copied": len(source_accounts),
    }


def ensure_next_fiscal_year(db: Session, fiscal_year: FiscalYear) -> tuple[FiscalYear, bool]:
    """The fiscal year after ``fiscal_year``; created (same length, chart copied) if missing.

    Returns (year, created).
    """
    start = fiscal_year.end_date + timedelta(days=1)
    existing = next_fiscal_year(db, fiscal_year)
    if existing is not None and existing.start_date == start:
        # created before this year had a chart: the balances alone would leave it without result accounts
        if db.query(Account.id).filter(Account.fiscal_year_id == existing.id).first() is None:
            if db.query(Account.id).filter(Account.fiscal_year_id == fiscal_year.id).first() is not None:
                copy_chart_of_accounts(db, existing, fiscal_year)
        return existing, False

    end = _twelve_months_from(start)
    if existing is not None:  # a later year exists, but not the one in between
        end = min(end, existing.start_date - timedelta(days=1))
    label = str(start.year) if start.year == end.year else f"{start.year}/{end.year}"
    new_year = FiscalYear(
        company_id=fiscal_year.company_id,
        year=start.year,
        label=label,
        start_date=start,
        end_date=end,
        is_closed=False,
    )
    db.add(new_year)
    db.flush()
    if db.query(Account.id).filter(Account.fiscal_year_id == fiscal_year.id).first() is not None:
        copy_chart_of_accounts(db, new_year, fiscal_year)
    return new_year, True


def _twelve_months_from(start: date) -> date:
    """Last day of a twelve-month year starting at ``start``.

    A first year that was shorter or longer than twelve months (förkortat or
    förlängt räkenskapsår) is followed by an ordinary twelve-month year.
    """
    try:
        one_year_later = start.replace(year=start.year + 1)
    except ValueError:  # starts on 29 February
        one_year_later = date(start.year + 1, 3, 1)
    return one_year_later - timedelta(days=1)
