"""Service for managing default account mappings"""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.default_account import DefaultAccount, DefaultAccountType
from app.models.fiscal_year import FiscalYear
from app.services.ledger_service import BookingError

# As on the page Kontoplan, under Standardkonton
LABELS = {
    DefaultAccountType.REVENUE_25: "Försäljning 25% moms",
    DefaultAccountType.REVENUE_12: "Försäljning 12% moms",
    DefaultAccountType.REVENUE_6: "Försäljning 6% moms",
    DefaultAccountType.REVENUE_0: "Försäljning 0% moms (export)",
    DefaultAccountType.VAT_OUTGOING_25: "Utgående moms 25%",
    DefaultAccountType.VAT_OUTGOING_12: "Utgående moms 12%",
    DefaultAccountType.VAT_OUTGOING_6: "Utgående moms 6%",
    DefaultAccountType.VAT_INCOMING_25: "Ingående moms 25%",
    DefaultAccountType.VAT_INCOMING_12: "Ingående moms 12%",
    DefaultAccountType.VAT_INCOMING_6: "Ingående moms 6%",
    DefaultAccountType.ACCOUNTS_RECEIVABLE: "Kundfordringar",
    DefaultAccountType.ACCOUNTS_PAYABLE: "Leverantörsskulder",
    DefaultAccountType.EXPENSE_DEFAULT: "Standardkostnadskonto",
}


def get_default_account(db: Session, company_id: int, fiscal_year_id: int, account_type: str) -> Account | None:
    """
    Get the default account for a given account type.
    Returns None if no default is configured.
    """
    default_mapping = (
        db.query(DefaultAccount)
        .filter(DefaultAccount.company_id == company_id, DefaultAccount.account_type == account_type)
        .first()
    )

    if not default_mapping:
        return None

    # Get the stored account to find its account_number
    stored_account = db.query(Account).filter(Account.id == default_mapping.account_id).first()
    if not stored_account:
        return None

    # Find the account with the same number in the target fiscal year
    return (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.fiscal_year_id == fiscal_year_id,
            Account.account_number == stored_account.account_number,
        )
        .first()
    )


def require_default_account(db: Session, company_id: int, fiscal_year: FiscalYear, account_type: str) -> Account:
    """The default account in the year, or a BookingError that says what the user has to do.

    An account that is chosen but missing in the year is not added: what is in the chart is the user's choice.
    """
    account = get_default_account(db, company_id, fiscal_year.id, account_type)
    if account:
        return account
    label = LABELS[account_type]
    chosen = (
        db.query(Account.account_number)
        .join(DefaultAccount, DefaultAccount.account_id == Account.id)
        .filter(DefaultAccount.company_id == company_id, DefaultAccount.account_type == account_type)
        .scalar()
    )
    if chosen is None:
        raise BookingError(
            f"Inget är bokfört. Standardkonto för {label} är inte valt. Välj ett på sidan Kontoplan, under Standardkonton."
        )
    raise BookingError(
        f"Inget är bokfört. Konto {chosen} är standardkonto för {label}, men finns inte i kontoplanen för "
        f"{fiscal_year.label}. Lägg till kontot på sidan Kontoplan, eller välj ett annat under Standardkonton."
    )


def require_vat_outgoing_account(db: Session, company_id: int, fiscal_year: FiscalYear, vat_rate: Decimal) -> Account:
    """The account for the VAT on a sale, or a BookingError."""
    kind = {
        25: DefaultAccountType.VAT_OUTGOING_25,
        12: DefaultAccountType.VAT_OUTGOING_12,
        6: DefaultAccountType.VAT_OUTGOING_6,
    }.get(float(vat_rate))
    if kind is None:
        raise BookingError(f"Inget är bokfört. Momsen måste vara 25, 12, 6 eller 0 %, inte {float(vat_rate):g} %.")
    return require_default_account(db, company_id, fiscal_year, kind)


def require_revenue_account(db: Session, company_id: int, fiscal_year: FiscalYear, vat_rate: Decimal) -> Account:
    """The account for a sale with this VAT rate, or a BookingError."""
    kind = {
        25: DefaultAccountType.REVENUE_25,
        12: DefaultAccountType.REVENUE_12,
        6: DefaultAccountType.REVENUE_6,
    }.get(float(vat_rate), DefaultAccountType.REVENUE_0)
    return require_default_account(db, company_id, fiscal_year, kind)


def set_default_account(db: Session, company_id: int, account_type: str, account_id: int) -> DefaultAccount:
    """
    Set or update a default account mapping.
    """
    # Check if mapping already exists
    existing = (
        db.query(DefaultAccount)
        .filter(DefaultAccount.company_id == company_id, DefaultAccount.account_type == account_type)
        .first()
    )

    if existing:
        existing.account_id = account_id
        db.commit()
        db.refresh(existing)
        return existing
    else:
        new_mapping = DefaultAccount(company_id=company_id, account_type=account_type, account_id=account_id)
        db.add(new_mapping)
        db.commit()
        db.refresh(new_mapping)
        return new_mapping


def initialize_default_accounts_from_existing(db: Session, company_id: int, fiscal_year_id: int) -> None:
    """
    Initialize default account mappings based on existing accounts.
    This is useful when importing SIE4 or setting up a new company.

    Tries to detect standard BAS accounts first, then falls back to searching by account number ranges.
    """
    # Map of account types to their common account numbers (BAS 2024 and Bokio variants)
    account_mapping = {
        # Revenue accounts by VAT rate
        DefaultAccountType.REVENUE_25: [3001, 3011],  # BAS uses 3001, some use 3011
        DefaultAccountType.REVENUE_12: [3002, 3012],
        DefaultAccountType.REVENUE_6: [3003, 3013],
        DefaultAccountType.REVENUE_0: [3106],  # Export sales
        # VAT accounts
        DefaultAccountType.VAT_OUTGOING_25: [2611, 2610],
        DefaultAccountType.VAT_OUTGOING_12: [2621, 2612],
        DefaultAccountType.VAT_OUTGOING_6: [2631, 2613],
        DefaultAccountType.VAT_INCOMING_25: [2640],
        DefaultAccountType.VAT_INCOMING_12: [2640],
        DefaultAccountType.VAT_INCOMING_6: [2640],
        # Receivables/Payables
        DefaultAccountType.ACCOUNTS_RECEIVABLE: [1510, 1500],
        DefaultAccountType.ACCOUNTS_PAYABLE: [2440, 2441],
        # Default expense
        DefaultAccountType.EXPENSE_DEFAULT: [6570, 6540],
    }

    for account_type, possible_numbers in account_mapping.items():
        # Try to find an account with one of the possible numbers
        for account_number in possible_numbers:
            account = (
                db.query(Account)
                .filter(
                    Account.company_id == company_id,
                    Account.fiscal_year_id == fiscal_year_id,
                    Account.account_number == account_number,
                )
                .first()
            )

            if account:
                # Set this as the default
                set_default_account(db, company_id, account_type, account.id)
                break


def get_revenue_account_for_vat_rate(
    db: Session, company_id: int, fiscal_year_id: int, vat_rate: Decimal
) -> Account | None:
    """
    Get the revenue account for a given VAT rate.
    Returns None if no default is configured.
    """
    vat_rate_float = float(vat_rate)

    if vat_rate_float == 25.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.REVENUE_25)
    elif vat_rate_float == 12.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.REVENUE_12)
    elif vat_rate_float == 6.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.REVENUE_6)
    else:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.REVENUE_0)


def get_vat_outgoing_account_for_rate(
    db: Session, company_id: int, fiscal_year_id: int, vat_rate: Decimal
) -> Account | None:
    """
    Get the outgoing VAT account for a given VAT rate.
    Returns None if no default is configured.
    """
    vat_rate_float = float(vat_rate)

    if vat_rate_float == 25.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.VAT_OUTGOING_25)
    elif vat_rate_float == 12.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.VAT_OUTGOING_12)
    elif vat_rate_float == 6.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.VAT_OUTGOING_6)
    else:
        return None


def get_vat_incoming_account_for_rate(
    db: Session, company_id: int, fiscal_year_id: int, vat_rate: Decimal
) -> Account | None:
    """
    Get the incoming VAT account for a given VAT rate.
    Returns None if no default is configured.
    """
    vat_rate_float = float(vat_rate)

    if vat_rate_float == 25.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.VAT_INCOMING_25)
    elif vat_rate_float == 12.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.VAT_INCOMING_12)
    elif vat_rate_float == 6.0:
        return get_default_account(db, company_id, fiscal_year_id, DefaultAccountType.VAT_INCOMING_6)
    else:
        return None
