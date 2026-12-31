from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.company import AccountingBasis, Company
from app.models.default_account import DefaultAccountType
from app.models.fiscal_year import FiscalYear
from app.models.invoice import Invoice, SupplierInvoice, SupplierInvoiceLine
from app.models.verification import TransactionLine, Verification
from app.services import default_account_service, ledger_service, reverse_charge


def get_fiscal_year_for_date(db: Session, company_id: int, transaction_date: date) -> FiscalYear:
    """
    Get the fiscal year for a given transaction date.
    Raises ValueError if no fiscal year is found.
    """
    fiscal_year = (
        db.query(FiscalYear)
        .filter(
            FiscalYear.company_id == company_id,
            FiscalYear.start_date <= transaction_date,
            FiscalYear.end_date >= transaction_date,
        )
        .first()
    )

    if not fiscal_year:
        raise ValueError(
            f"No fiscal year found for date {transaction_date}. Please create a fiscal year that includes this date."
        )

    return fiscal_year


ORE = Decimal("0.01")

NOT_VAT_REGISTERED = (
    "Företaget är inte momsregistrerat och får därför inte ta ut moms. Sätt momsen till 0 % på alla rader, "
    "eller ändra momsregistreringen i företagets inställningar."
)


def cost_and_input_vat(company: Company, net: Decimal, vat: Decimal) -> tuple[Decimal, Decimal]:
    """What a purchase costs and the VAT that can be deducted.

    A company that is not registered for VAT may not deduct it (13 kap. ML), so
    the VAT is part of the cost.
    """
    return (net, vat) if company.is_vat_registered else (net + vat, Decimal("0"))


def _account_in_year(db: Session, account_id: int, fiscal_year: FiscalYear) -> Account | None:
    """The account a line points at, in the year of the verification.

    Accounts are kept per fiscal year and an invoice line has the one of the
    invoice's year. A payment the year after must use that year's account, or it
    would change the balances of the old year.
    """
    from app.services import account_service

    account = db.query(Account).filter(Account.id == account_id).first()
    if account is None or account.fiscal_year_id == fiscal_year.id:
        return account
    return account_service.ensure_account(
        db, fiscal_year.company_id, fiscal_year.id, account.account_number, name=account.name
    )


def _purchase_account(
    db: Session, invoice: SupplierInvoice, line: SupplierInvoiceLine, fiscal_year: FiscalYear
) -> Account:
    """Where a line of a supplier invoice is booked: its own account, or the default for its kind."""
    from app.services import account_service

    if line.account_id:
        return _account_in_year(db, line.account_id, fiscal_year)
    number = reverse_charge.purchase_account(invoice.vat_type, line.vat_rate)
    if number:
        return account_service.ensure_account(db, invoice.company_id, fiscal_year.id, number)
    account = default_account_service.get_default_account(
        db, invoice.company_id, fiscal_year.id, DefaultAccountType.EXPENSE_DEFAULT
    )
    if not account:
        raise ValueError("Standardkonto för kostnader saknas. Välj ett konto på raden eller ange ett standardkonto.")
    return account


def _book_reverse_charge(
    db: Session,
    verification: Verification,
    invoice: SupplierInvoice,
    fiscal_year: FiscalYear,
    purchases: list[tuple[int, Decimal, Decimal]],
) -> None:
    """The Swedish VAT that the buyer accounts for on a purchase from another EU country."""
    from app.services import account_service

    if not reverse_charge.is_eu(invoice.vat_type) or not invoice.company.is_vat_registered:
        return
    for number, amount in reverse_charge.postings(invoice.vat_type, purchases):
        account = account_service.ensure_account(db, invoice.company_id, fiscal_year.id, number)
        db.add(
            TransactionLine(
                verification_id=verification.id,
                account_id=account.id,
                debit=max(amount, Decimal("0")),
                credit=max(-amount, Decimal("0")),
                description="Omvänd moms, inköp från EU",
            )
        )
        account.current_balance = Decimal(account.current_balance or 0) + amount


# Where the part of a payment goes that is more than what is left on the invoice
OVERPAID_BY_CUSTOMER = 2420  # we owe it to the customer
OVERPAID_TO_SUPPLIER = 1680  # the supplier owes it to us


def split_payment(invoice: Invoice | SupplierInvoice, amount: Decimal) -> tuple[Decimal, Decimal]:
    """A payment as what settles the invoice and what is too much."""
    settled = min(amount, invoice.total_amount - (invoice.paid_amount or Decimal("0")))
    return settled, amount - settled


def _book_overpayment(
    db: Session, verification: Verification, fiscal_year: FiscalYear, number: int, debit: Decimal, credit: Decimal
) -> None:
    """The part that is too much. It is neither a sale nor a cost, so it has no VAT."""
    from app.services import account_service

    if not debit and not credit:
        return
    account = account_service.ensure_account(db, fiscal_year.company_id, fiscal_year.id, number)
    db.add(
        TransactionLine(
            verification_id=verification.id,
            account_id=account.id,
            debit=debit,
            credit=credit,
            description="Betalt för mycket",
        )
    )
    account.current_balance = Decimal(account.current_balance or 0) + debit - credit


def _settle_rounding(db: Session, verification: Verification) -> None:
    """Put the öre left by rounding each line on the largest revenue or cost line,
    so that the verification balances."""
    db.flush()
    lines = db.query(TransactionLine).filter(TransactionLine.verification_id == verification.id).all()
    difference = sum((Decimal(line.debit) - Decimal(line.credit) for line in lines), Decimal("0"))
    result_lines = [line for line in lines if line.account.account_number >= 3000]
    if not difference or abs(difference) >= 1 or not result_lines:
        return
    line = max(result_lines, key=lambda row: abs(Decimal(row.debit) - Decimal(row.credit)))
    if line.credit:
        line.credit = Decimal(line.credit) + difference
    else:
        line.debit = Decimal(line.debit) - difference
    line.account.current_balance = Decimal(line.account.current_balance or 0) - difference


def create_invoice_verification(db: Session, invoice: Invoice, description: str | None = None) -> Verification:
    """
    Create automatic verification when invoice is created/sent

    Debit:  1510 Kundfordringar
    Credit: 3xxx Revenue accounts (from invoice lines)
    Credit: 26xx VAT accounts (based on VAT rates)
    """

    # Get fiscal year for this invoice date
    fiscal_year = get_fiscal_year_for_date(db, invoice.company_id, invoice.invoice_date)

    # Get next verification number
    from app.routers.verifications import get_next_verification_number

    ledger_service.assert_period_open(db, invoice.company_id, invoice.invoice_date)
    ver_number = get_next_verification_number(db, invoice.company_id, "A", fiscal_year.id)

    # Create verification
    verification = Verification(
        company_id=invoice.company_id,
        fiscal_year_id=fiscal_year.id,
        verification_number=ver_number,
        series="A",
        transaction_date=invoice.invoice_date,
        description=description or f"Faktura {invoice.invoice_number} - {invoice.customer.name}",
        registration_date=date.today(),
    )
    db.add(verification)
    db.flush()

    # Debit: Customer receivables
    receivables_account = default_account_service.get_default_account(
        db, invoice.company_id, fiscal_year.id, DefaultAccountType.ACCOUNTS_RECEIVABLE
    )

    if not receivables_account:
        raise ValueError(
            "Default accounts receivable account not configured. Please configure default accounts or import BAS accounts."
        )

    debit_line = TransactionLine(
        verification_id=verification.id,
        account_id=receivables_account.id,
        debit=invoice.total_amount,
        credit=Decimal("0"),
        description=f"Faktura {invoice.invoice_number}",
    )
    db.add(debit_line)
    receivables_account.current_balance += invoice.total_amount

    # Credit: Revenue accounts (from invoice lines)
    vat_by_rate = {}  # Track VAT amounts by rate

    for line in invoice.invoice_lines:
        # Revenue account - use line's account or default based on VAT rate
        if line.account_id:
            account = _account_in_year(db, line.account_id, fiscal_year)
        else:
            # Get default revenue account based on VAT rate
            account = default_account_service.get_revenue_account_for_vat_rate(
                db, invoice.company_id, fiscal_year.id, line.vat_rate
            )

            if not account:
                raise ValueError(
                    f"Default revenue account for VAT rate {line.vat_rate}% not configured. Please configure default accounts or import BAS accounts."
                )

        credit_line = TransactionLine(
            verification_id=verification.id,
            account_id=account.id,
            debit=Decimal("0"),
            credit=line.net_amount,
            description=line.description,
        )
        db.add(credit_line)
        account.current_balance -= line.net_amount  # Revenue decreases account balance

        # Accumulate VAT by rate
        vat_rate = float(line.vat_rate)
        if vat_rate > 0:
            if vat_rate not in vat_by_rate:
                vat_by_rate[vat_rate] = Decimal("0")
            vat_by_rate[vat_rate] += line.vat_amount

    # Credit: VAT accounts
    for vat_rate, vat_amount in vat_by_rate.items():
        vat_account = default_account_service.get_vat_outgoing_account_for_rate(
            db, invoice.company_id, fiscal_year.id, Decimal(str(vat_rate))
        )

        if vat_account:
            vat_line = TransactionLine(
                verification_id=verification.id,
                account_id=vat_account.id,
                debit=Decimal("0"),
                credit=vat_amount,
                description=f"Utgående moms {int(vat_rate)}%",
            )
            db.add(vat_line)
            vat_account.current_balance -= vat_amount

    _settle_rounding(db, verification)
    db.flush()
    db.refresh(verification)
    return verification


def create_invoice_payment_verification(
    db: Session,
    invoice: Invoice,
    paid_date: date,
    paid_amount: Decimal,
    bank_account_id: int | None = None,
    accounting_basis: AccountingBasis = AccountingBasis.ACCRUAL,
) -> Verification:
    """
    Create automatic verification when invoice is paid.

    Accrual method (ACCRUAL):
        Debit:  1930 Bank account
        Credit: 1510 Customer receivables

    Cash method (CASH):
        Debit:  1930 Bank account
        Credit: 3xxx Revenue accounts (proportional per line)
        Credit: 26xx VAT outgoing accounts (proportional by VAT rate)

    What is more than the rest of the invoice is credited to 2420, with both methods.
    """

    # Get fiscal year for payment date
    fiscal_year = get_fiscal_year_for_date(db, invoice.company_id, paid_date)
    ledger_service.assert_period_open(db, invoice.company_id, paid_date)
    settled, too_much = split_payment(invoice, paid_amount)

    from app.routers.verifications import get_next_verification_number

    ver_number = get_next_verification_number(db, invoice.company_id, "A", fiscal_year.id)

    verification = Verification(
        company_id=invoice.company_id,
        fiscal_year_id=fiscal_year.id,
        verification_number=ver_number,
        series="A",
        transaction_date=paid_date,
        description=f"Betalning faktura {invoice.invoice_number} - {invoice.customer.name}",
        registration_date=date.today(),
    )
    db.add(verification)
    db.flush()

    # Debit: Bank account
    if not bank_account_id:
        bank_account = (
            db.query(Account)
            .filter(
                Account.company_id == invoice.company_id,
                Account.fiscal_year_id == fiscal_year.id,
                Account.account_number == 1930,
            )
            .first()
        )
    else:
        # the web page sends the account of the year that is selected there
        bank_account = _account_in_year(db, bank_account_id, fiscal_year)

    if not bank_account:
        raise ValueError("Bank account not found")

    debit_line = TransactionLine(
        verification_id=verification.id,
        account_id=bank_account.id,
        debit=paid_amount,
        credit=Decimal("0"),
        description=f"Betalning faktura {invoice.invoice_number}",
    )
    db.add(debit_line)
    bank_account.current_balance += paid_amount

    # Cash method books revenue on payment, unless the invoice is already booked:
    # the year-end closing books invoices that are unpaid at the end of the year,
    # and their later payment only clears the receivable.
    if accounting_basis == AccountingBasis.CASH and invoice.invoice_verification_id is None:
        # Cash method: Credit revenue and VAT accounts (proportionally for partial payments)
        payment_ratio = settled / invoice.total_amount
        vat_by_rate: dict[float, Decimal] = {}

        for line in invoice.invoice_lines:
            proportional_net = (line.net_amount * payment_ratio).quantize(ORE, rounding=ROUND_HALF_UP)

            # Revenue account - use line's account or default based on VAT rate
            if line.account_id:
                account = _account_in_year(db, line.account_id, fiscal_year)
            else:
                account = default_account_service.get_revenue_account_for_vat_rate(
                    db, invoice.company_id, fiscal_year.id, line.vat_rate
                )
                if not account:
                    raise ValueError(f"Default revenue account for VAT rate {line.vat_rate}% not configured.")

            credit_line = TransactionLine(
                verification_id=verification.id,
                account_id=account.id,
                debit=Decimal("0"),
                credit=proportional_net,
                description=line.description,
            )
            db.add(credit_line)
            account.current_balance -= proportional_net

            # Accumulate VAT by rate
            vat_rate = float(line.vat_rate)
            if vat_rate > 0:
                proportional_vat = (line.vat_amount * payment_ratio).quantize(ORE, rounding=ROUND_HALF_UP)
                if vat_rate not in vat_by_rate:
                    vat_by_rate[vat_rate] = Decimal("0")
                vat_by_rate[vat_rate] += proportional_vat

        # Credit: VAT outgoing accounts
        for vat_rate, vat_amount in vat_by_rate.items():
            vat_account = default_account_service.get_vat_outgoing_account_for_rate(
                db, invoice.company_id, fiscal_year.id, Decimal(str(vat_rate))
            )
            if vat_account:
                vat_line = TransactionLine(
                    verification_id=verification.id,
                    account_id=vat_account.id,
                    debit=Decimal("0"),
                    credit=vat_amount,
                    description=f"Utgående moms {int(vat_rate)}%",
                )
                db.add(vat_line)
                vat_account.current_balance -= vat_amount
    else:
        # Accrual method: Credit customer receivables
        receivables_account = default_account_service.get_default_account(
            db, invoice.company_id, fiscal_year.id, DefaultAccountType.ACCOUNTS_RECEIVABLE
        )

        if not receivables_account:
            raise ValueError("Default accounts receivable account not configured.")

        credit_line = TransactionLine(
            verification_id=verification.id,
            account_id=receivables_account.id,
            debit=Decimal("0"),
            credit=settled,
            description=f"Betalning faktura {invoice.invoice_number}",
        )
        db.add(credit_line)
        receivables_account.current_balance -= settled

    _book_overpayment(db, verification, fiscal_year, OVERPAID_BY_CUSTOMER, Decimal("0"), too_much)
    _settle_rounding(db, verification)
    db.flush()
    db.refresh(verification)
    return verification


def create_supplier_invoice_verification(
    db: Session, supplier_invoice: SupplierInvoice, description: str | None = None
) -> Verification:
    """
    Create automatic verification when supplier invoice is registered

    Debit:  6xxx Expense accounts (from invoice lines)
    Debit:  2640 Ingående moms (input VAT, part of the cost if the company is not VAT registered)
    Credit: 2440 Leverantörsskulder (accounts payable)
    """

    # Get fiscal year for this invoice date
    fiscal_year = get_fiscal_year_for_date(db, supplier_invoice.company_id, supplier_invoice.invoice_date)
    ledger_service.assert_period_open(db, supplier_invoice.company_id, supplier_invoice.invoice_date)

    from app.routers.verifications import get_next_verification_number

    ver_number = get_next_verification_number(db, supplier_invoice.company_id, "A", fiscal_year.id)

    verification = Verification(
        company_id=supplier_invoice.company_id,
        fiscal_year_id=fiscal_year.id,
        verification_number=ver_number,
        series="A",
        transaction_date=supplier_invoice.invoice_date,
        description=description
        or f"Leverantörsfaktura {supplier_invoice.supplier_invoice_number} - {supplier_invoice.supplier.name}",
        registration_date=date.today(),
    )
    db.add(verification)
    db.flush()

    # Debit: Expense accounts (from invoice lines)
    total_vat = Decimal("0")
    purchases: list[tuple[int, Decimal, Decimal]] = []

    for line in supplier_invoice.supplier_invoice_lines:
        account = _purchase_account(db, supplier_invoice, line, fiscal_year)
        purchases.append((account.account_number, line.net_amount, line.vat_rate))

        cost, vat = cost_and_input_vat(supplier_invoice.company, line.net_amount, line.vat_amount)
        debit_line = TransactionLine(
            verification_id=verification.id,
            account_id=account.id,
            debit=cost,
            credit=Decimal("0"),
            description=line.description,
        )
        db.add(debit_line)
        account.current_balance += cost  # Expense increases account balance

        total_vat += vat

    # Debit: Input VAT
    if total_vat > 0:
        # Use 25% incoming VAT account as default for now
        # TODO: Track VAT by rate in supplier invoices too
        vat_account = default_account_service.get_default_account(
            db, supplier_invoice.company_id, fiscal_year.id, DefaultAccountType.VAT_INCOMING_25
        )

        if vat_account:
            vat_line = TransactionLine(
                verification_id=verification.id,
                account_id=vat_account.id,
                debit=total_vat,
                credit=Decimal("0"),
                description="Ingående moms",
            )
            db.add(vat_line)
            vat_account.current_balance += total_vat

    _book_reverse_charge(db, verification, supplier_invoice, fiscal_year, purchases)

    # Credit: Accounts payable
    payables_account = default_account_service.get_default_account(
        db, supplier_invoice.company_id, fiscal_year.id, DefaultAccountType.ACCOUNTS_PAYABLE
    )

    if not payables_account:
        raise ValueError(
            "Default accounts payable account not configured. Please configure default accounts or import BAS accounts."
        )

    credit_line = TransactionLine(
        verification_id=verification.id,
        account_id=payables_account.id,
        debit=Decimal("0"),
        credit=supplier_invoice.total_amount,
        description=f"Faktura {supplier_invoice.supplier_invoice_number}",
    )
    db.add(credit_line)
    payables_account.current_balance -= supplier_invoice.total_amount

    _settle_rounding(db, verification)
    db.flush()
    db.refresh(verification)
    return verification


def create_supplier_invoice_payment_verification(
    db: Session,
    supplier_invoice: SupplierInvoice,
    paid_date: date,
    paid_amount: Decimal,
    bank_account_id: int | None = None,
    accounting_basis: AccountingBasis = AccountingBasis.ACCRUAL,
) -> Verification:
    """
    Create automatic verification when supplier invoice is paid.

    Accrual method (ACCRUAL):
        Debit:  2440 Accounts payable
        Credit: 1930 Bank account

    Cash method (CASH):
        Debit:  6xxx Expense accounts (proportional per line)
        Debit:  2640 Input VAT (proportional)
        Credit: 1930 Bank account

    What is more than the rest of the invoice is debited to 1680, with both methods.
    """

    # Get fiscal year for payment date
    fiscal_year = get_fiscal_year_for_date(db, supplier_invoice.company_id, paid_date)
    ledger_service.assert_period_open(db, supplier_invoice.company_id, paid_date)
    settled, too_much = split_payment(supplier_invoice, paid_amount)

    from app.routers.verifications import get_next_verification_number

    ver_number = get_next_verification_number(db, supplier_invoice.company_id, "A", fiscal_year.id)

    verification = Verification(
        company_id=supplier_invoice.company_id,
        fiscal_year_id=fiscal_year.id,
        verification_number=ver_number,
        series="A",
        transaction_date=paid_date,
        description=f"Betalning faktura {supplier_invoice.supplier_invoice_number} - {supplier_invoice.supplier.name}",
        registration_date=date.today(),
    )
    db.add(verification)
    db.flush()

    # As for customer invoices: one booked in the year-end closing is paid against the payable
    if accounting_basis == AccountingBasis.CASH and supplier_invoice.invoice_verification_id is None:
        # Cash method: Debit expense and VAT accounts (proportionally for partial payments)
        payment_ratio = settled / supplier_invoice.total_amount
        total_proportional_vat = Decimal("0")
        purchases: list[tuple[int, Decimal, Decimal]] = []

        for line in supplier_invoice.supplier_invoice_lines:
            proportional_net = (line.net_amount * payment_ratio).quantize(ORE, rounding=ROUND_HALF_UP)
            proportional_vat = (line.vat_amount * payment_ratio).quantize(ORE, rounding=ROUND_HALF_UP)
            cost, vat = cost_and_input_vat(supplier_invoice.company, proportional_net, proportional_vat)
            total_proportional_vat += vat

            account = _purchase_account(db, supplier_invoice, line, fiscal_year)
            purchases.append((account.account_number, proportional_net, line.vat_rate))

            debit_line = TransactionLine(
                verification_id=verification.id,
                account_id=account.id,
                debit=cost,
                credit=Decimal("0"),
                description=line.description,
            )
            db.add(debit_line)
            account.current_balance += cost

        # Debit: Input VAT (proportional)
        if total_proportional_vat > 0:
            # TODO: Track VAT by rate in supplier invoices too
            vat_account = default_account_service.get_default_account(
                db, supplier_invoice.company_id, fiscal_year.id, DefaultAccountType.VAT_INCOMING_25
            )
            if vat_account:
                vat_line = TransactionLine(
                    verification_id=verification.id,
                    account_id=vat_account.id,
                    debit=total_proportional_vat,
                    credit=Decimal("0"),
                    description="Ingående moms",
                )
                db.add(vat_line)
                vat_account.current_balance += total_proportional_vat

        _book_reverse_charge(db, verification, supplier_invoice, fiscal_year, purchases)
    else:
        # Accrual method: Debit accounts payable
        payables_account = default_account_service.get_default_account(
            db, supplier_invoice.company_id, fiscal_year.id, DefaultAccountType.ACCOUNTS_PAYABLE
        )

        if not payables_account:
            raise ValueError("Default accounts payable account not configured.")

        debit_line = TransactionLine(
            verification_id=verification.id,
            account_id=payables_account.id,
            debit=settled,
            credit=Decimal("0"),
            description=f"Betalning faktura {supplier_invoice.supplier_invoice_number}",
        )
        db.add(debit_line)
        payables_account.current_balance += settled

    # Credit: Bank account (same for both methods)
    if not bank_account_id:
        bank_account = (
            db.query(Account)
            .filter(
                Account.company_id == supplier_invoice.company_id,
                Account.fiscal_year_id == fiscal_year.id,
                Account.account_number == 1930,
            )
            .first()
        )
    else:
        # the web page sends the account of the year that is selected there
        bank_account = _account_in_year(db, bank_account_id, fiscal_year)

    if not bank_account:
        raise ValueError("Bank account not found")

    credit_line = TransactionLine(
        verification_id=verification.id,
        account_id=bank_account.id,
        debit=Decimal("0"),
        credit=paid_amount,
        description=f"Betalning faktura {supplier_invoice.supplier_invoice_number}",
    )
    db.add(credit_line)
    bank_account.current_balance -= paid_amount

    _book_overpayment(db, verification, fiscal_year, OVERPAID_TO_SUPPLIER, too_much, Decimal("0"))
    _settle_rounding(db, verification)
    db.flush()
    db.refresh(verification)
    return verification
