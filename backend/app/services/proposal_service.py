"""Proposals: what an AI suggests is tried out, shown to a person, and booked if they approve it.

The same code does the trial and the booking. The trial runs in a transaction that
is rolled back, so the person sees exactly what will be booked: accounts, VAT, new
suppliers and accounts, and any reason why it cannot be done. Only a person can
approve, and what they approve is compared with what they were shown.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException, status
from pydantic import BaseModel, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.attachment import Attachment, AttachmentLink, AttachmentRole, EntityType
from app.models.company import AccountingBasis, Company
from app.models.customer import Customer, Supplier
from app.models.default_account import DefaultAccountType
from app.models.expense import Expense, ExpenseStatus
from app.models.fiscal_year import FiscalYear
from app.models.invoice import (
    Invoice,
    InvoicePayment,
    InvoiceStatus,
    PaymentStatus,
    SupplierInvoice,
    SupplierInvoicePayment,
)
from app.models.proposal import Proposal, ProposalAttachment, ProposalStatus
from app.models.user import User
from app.models.verification import TransactionLine, Verification
from app.schemas.invoice import (
    InvoiceCreate,
    InvoiceLineCreate,
    MarkPaidRequest,
    SupplierInvoiceCreate,
    SupplierInvoiceLineCreate,
)
from app.schemas.proposal import (
    PAYLOADS,
    CustomerInvoicePayload,
    ExpensePayload,
    PaymentPayload,
    ReversalPayload,
    SupplierInvoicePayload,
    VerificationPayload,
)
from app.services import (
    account_service,
    audit_service,
    correction_service,
    default_account_service,
    fixed_asset_service,
    invoicing_service,
    ledger_service,
    reverse_charge,
    vat_report_service,
)
from app.services.expense_service import create_expense_verification
from app.services.pdf_service import format_sek

ZERO = Decimal("0")

# What the bookkeeping needs a receipt or invoice for. The others have one already, or are one.
NEEDS_DOCUMENT = {"verification", "supplier_invoice", "expense"}

REVERSE_CHARGE_BOXES = {"20", "21", "22", "23", "24", "30", "31", "32"}
_BOX_TEXT = {
    "20": "varuköp från EU",
    "21": "tjänsteköp från EU",
    "22": "tjänsteköp utanför EU",
    "23": "varuköp med omvänd moms",
    "24": "tjänsteköp med omvänd moms",
    "30": "utgående moms",
    "31": "utgående moms",
    "32": "utgående moms",
    "48": "ingående moms",
}


class ProposalError(ValueError):
    """The proposal cannot be carried out, with the reason for the person or the AI."""


def _kr(amount: Decimal) -> str:
    return f"{format_sek(amount)} kr"


# ---------------------------------------------------------------------------
# carrying out
# ---------------------------------------------------------------------------


@dataclass
class Outcome:
    """What carrying out a proposal did, in the order a person is shown it."""

    company: Company
    user: User
    attachment_ids: list[int]
    trial: bool
    strict: bool  # when an AI makes the proposal: it should use what is already in the register
    title: str = ""
    when: date | None = None
    steps: list[dict] = field(default_factory=list)
    verifications: list[Verification] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    known_accounts: set[int] = field(default_factory=set)
    amount: Decimal | None = None

    def step(self, kind: str, title: str, lead: str, facts: list[tuple[str, str | None]], *, edit=None, record=None):
        """``edit``: the form a person can change it in. ``record``: what it became, once it is real."""
        row = {"kind": kind, "title": title, "lead": lead, "edit": edit}
        row["facts"] = [{"label": label, "value": value} for label, value in facts if value]
        if record is not None and not self.trial:
            row["record"] = {"type": kind, "id": record.id}
        self.steps.append(row)
        return row

    def book(self, verification: Verification, *, title: str = "Verifikation", edit: str | None = None) -> None:
        self.verifications.append(verification)
        facts = [("Datum", verification.transaction_date.isoformat()), ("Serie", verification.series)]
        row = self.step("verification", title, verification.description, facts, edit=edit, record=verification)
        if not self.trial:
            row["number"] = f"{verification.series}{verification.verification_number}"
            row["fiscal_year"] = verification.fiscal_year.label  # the numbers start over every year
        row["lines"] = [
            {
                "account_number": line.account.account_number,
                "account_name": line.account.name,
                "debit": float(line.debit),
                "credit": float(line.credit),
                "description": line.description,
                "new_account": line.account_id not in self.known_accounts,
            }
            for line in sorted(verification.transaction_lines, key=lambda line: line.id)
        ]


def _fiscal_year(db: Session, company: Company, when: date) -> FiscalYear:
    year = fixed_asset_service.fiscal_year_for_date(db, company.id, when)
    if year is None:
        raise ProposalError(f"Det finns inget räkenskapsår för {when.isoformat()}. Lägg upp det i Reknir först.")
    return year


def _account(db: Session, company: Company, year: FiscalYear, number: int) -> Account:
    """The account in the chart. One that BAS has but the chart lacks is added, others are refused."""
    account = account_service.find_account(db, company.id, year.id, number)
    if account is None:
        if account_service.bas_name(number) is None:
            raise ProposalError(f"Konto {number} finns inte i kontoplanen för {year.label}.")
        return account_service.ensure_account(db, company.id, year.id, number)
    if not account.active:
        raise ProposalError(f"Konto {number} {account.name} är inaktivt i kontoplanen.")
    return account


def _link_documents(db: Session, out: Outcome, entity_type: EntityType, entity_id: int, role=AttachmentRole.ORIGINAL):
    for order, attachment_id in enumerate(out.attachment_ids):
        db.add(
            AttachmentLink(
                attachment_id=attachment_id, entity_type=entity_type, entity_id=entity_id, role=role, sort_order=order
            )
        )
    db.flush()


def _digits(value: str | None) -> str:
    return "".join(c for c in value or "" if c.isdigit())


def _contact(db: Session, out: Outcome, model, contact_id: int | None, new: BaseModel | None):
    """A supplier or customer from the register, or a new one. Returns it and whether it is new."""
    swedish = "Leverantören" if model is Supplier else "Kunden"
    mine = db.query(model).filter(model.company_id == out.company.id)
    if new is None:
        contact = mine.filter(model.id == contact_id).first()
        if contact is None:
            raise ProposalError(f"{swedish} med id {contact_id} finns inte i företaget.")
        return contact, False

    number = _digits(new.org_number)[-10:]
    for contact in mine.order_by(model.id):
        same_number = number and _digits(contact.org_number)[-10:] == number
        if not same_number and contact.name.strip().casefold() != new.name.casefold():
            continue
        if out.strict:
            raise ProposalError(f"{swedish} {contact.name} finns redan i registret med id {contact.id}. Använd den.")
        out.notes.append(f"{swedish} {contact.name} finns redan i registret och används.")
        for name, label in (("bankgiro_number", "Bankgiro"), ("plusgiro_number", "Plusgiro")):
            theirs = getattr(new, name, None)
            if theirs and _digits(getattr(contact, name)) != _digits(theirs):
                registered = getattr(contact, name) or "inget"
                out.warnings.append(f"{label} skiljer sig: {theirs} i förslaget, {registered} i registret")
        return contact, False

    contact = model(company_id=out.company.id, **new.model_dump())
    db.add(contact)
    db.flush()
    return contact, True


def _contact_facts(contact) -> list[tuple[str, str | None]]:
    facts = [("Org.nr", contact.org_number)]
    for name, label in (("bankgiro_number", "Bankgiro"), ("plusgiro_number", "Plusgiro"), ("iban", "IBAN")):
        facts.append((label, getattr(contact, name, None)))
    if contact.country and contact.country != "Sverige":
        facts.append(("Land", contact.country))
    return [*facts, ("Betalningsvillkor", f"{contact.payment_terms_days} dagar")]


def _verification(db: Session, out: Outcome, data: VerificationPayload, title: str = "Verifikation") -> Verification:
    year = _fiscal_year(db, out.company, data.transaction_date)
    for row in data.lines:
        _account(db, out.company, year, row.account_number)
        if not out.company.is_vat_registered and 2610 <= row.account_number <= 2649:
            raise ProposalError(
                "Företaget är inte momsregistrerat, så moms varken tas ut eller dras av. Momsen på ett inköp är en "
                f"del av kostnaden. Ta bort raden på konto {row.account_number}."
            )
    verification = ledger_service.post_verification(
        db,
        company_id=out.company.id,
        fiscal_year=year,
        series=data.series,
        transaction_date=data.transaction_date,
        description=data.description,
        lines=[ledger_service.PostingLine(r.account_number, r.debit, r.credit, r.description) for r in data.lines],
    )
    db.refresh(verification)
    out.book(verification, title=title, edit="verification")
    return verification


def _do_verification(db: Session, out: Outcome, data: VerificationPayload) -> None:
    verification = _verification(db, out, data)
    out.title, out.when = data.description, data.transaction_date
    _link_documents(db, out, EntityType.VERIFICATION, verification.id)


def _do_supplier_invoice(db: Session, out: Outcome, data: SupplierInvoicePayload) -> None:
    company = out.company
    year = _fiscal_year(db, company, data.invoice_date)
    supplier, is_new = _contact(db, out, Supplier, data.supplier_id, data.new_supplier)
    if is_new:
        out.step("supplier", "Ny leverantör", supplier.name, _contact_facts(supplier), edit="supplier", record=supplier)
        for name, label in (("bankgiro_number", "bankgiro"), ("plusgiro_number", "plusgiro"), ("iban", "IBAN")):
            if getattr(supplier, name):
                out.warnings.append(f"Nytt {label}: jämför {getattr(supplier, name)} med fakturan")

    lines = []
    for row in data.lines:
        # A purchase from another EU country has an account of its own if none is given, the 45xx of its VAT rate
        if not row.account_number and not reverse_charge.is_eu(data.vat_type):
            raise ProposalError(f"Ange kostnadskonto för raden ”{row.description}”.")
        account = _account(db, company, year, row.account_number) if row.account_number else None
        lines.append(
            SupplierInvoiceLineCreate(
                **row.model_dump(exclude={"account_number"}), account_id=account.id if account else None
            )
        )
    invoice = invoicing_service.create_supplier_invoice(
        db,
        SupplierInvoiceCreate(
            company_id=company.id,
            supplier_id=supplier.id,
            supplier_invoice_lines=lines,
            **data.model_dump(exclude={"supplier_id", "new_supplier", "lines", "total_amount", "payment"}),
        ),
    )
    if out.strict and data.total_amount is not None and abs(invoice.total_amount - data.total_amount) >= 1:
        raise ProposalError(
            f"Raderna blir {_kr(invoice.total_amount)}, men fakturan är på {_kr(data.total_amount)}. Kontrollera antal, "
            "pris utan moms och momssats på varje rad."
        )
    _link_documents(db, out, EntityType.SUPPLIER_INVOICE, invoice.id)
    vat = {"eu_goods": "Vara från EU, omvänd moms", "eu_services": "Tjänst från EU, omvänd moms"}.get(invoice.vat_type)
    out.step(
        "supplier_invoice",
        "Leverantörsfaktura",
        f"Faktura {invoice.supplier_invoice_number}" + ("" if is_new else f" från {supplier.name}"),
        [
            ("Fakturadatum", invoice.invoice_date.isoformat()),
            ("Förfaller", invoice.due_date.isoformat()),
            ("Belopp", _kr(invoice.total_amount)),
            ("Moms", vat),
        ],
        edit="supplier_invoice",
        record=invoice,
    )
    out.title, out.when = f"Leverantörsfaktura: {supplier.name}", invoice.invoice_date
    out.amount = invoice.total_amount

    verification = invoicing_service.register_supplier_invoice(db, invoice)
    if verification:
        out.book(verification)
    if data.payment:
        _pay(
            db,
            out,
            invoice,
            data.payment.payment_date,
            None,
            data.payment.account_number,
            None,
            edit="payment",
        )
    elif verification is None:
        out.notes.append("Med kontantmetoden bokförs fakturan när den betalas, så det blir ingen verifikation nu.")
    paid_on = data.payment.payment_date if data.payment else None
    if (
        invoice.vat_type == reverse_charge.EU_GOODS
        and company.accounting_basis == AccountingBasis.CASH
        and (
            paid_on is None or (paid_on.year, paid_on.month) != (invoice.invoice_date.year, invoice.invoice_date.month)
        )
    ):
        out.warnings.append(
            "Momsen på varor från EU hör till perioden då varan levererades eller fakturan ställdes ut, även med "
            "kontantmetoden. Reknir bokför den när fakturan betalas. Kontrollera att det blir samma momsperiod"
        )


def _do_customer_invoice(db: Session, out: Outcome, data: CustomerInvoicePayload) -> None:
    company = out.company
    year = _fiscal_year(db, company, data.invoice_date)
    customer, is_new = _contact(db, out, Customer, data.customer_id, data.new_customer)
    if is_new:
        out.step("customer", "Ny kund", customer.name, _contact_facts(customer), edit="customer", record=customer)
    lines = []
    for row in data.lines:
        if not row.vat_rate and not row.account_number:
            raise ProposalError(
                f"Raden ”{row.description}” har 0 % moms. Ange intäktskonto, till exempel 3004 för momsfri försäljning "
                "inom Sverige, så att den hamnar rätt i momsdeklarationen."
            )
        account = _account(db, company, year, row.account_number) if row.account_number else None
        lines.append(
            InvoiceLineCreate(**row.model_dump(exclude={"account_number"}), account_id=account.id if account else None)
        )
    invoice = invoicing_service.create_invoice(
        db,
        InvoiceCreate(
            company_id=company.id,
            customer_id=customer.id,
            invoice_lines=lines,
            **data.model_dump(exclude={"customer_id", "new_customer", "lines"}),
        ),
    )
    _link_documents(db, out, EntityType.INVOICE, invoice.id, AttachmentRole.SUPPORTING)
    verification = invoicing_service.issue_invoice(db, invoice, out.user, archive_pdf=not out.trial)
    out.step(
        "customer_invoice",
        "Kundfaktura",
        f"Faktura {invoice.invoice_number} till {customer.name}",
        [
            ("Fakturadatum", invoice.invoice_date.isoformat()),
            ("Förfaller", invoice.due_date.isoformat()),
            ("Belopp", _kr(invoice.total_amount)),
            ("Varav moms", _kr(invoice.vat_amount) if invoice.vat_amount else None),
        ],
        edit="customer_invoice",
        record=invoice,
    )
    out.title, out.when, out.amount = f"Kundfaktura: {customer.name}", invoice.invoice_date, invoice.total_amount
    if verification:
        out.book(verification)
    else:
        out.notes.append("Med kontantmetoden bokförs fakturan när kunden betalar, så det blir ingen verifikation nu.")
    out.notes.append("Reknir skickar inte fakturan till kunden. Ladda ner den som PDF under Fakturor och skicka den.")


def _pay(db: Session, out: Outcome, invoice, when: date, amount: Decimal | None, account_number: int, reference, edit):
    account = _account(db, out.company, _fiscal_year(db, out.company, when), account_number)
    payment = MarkPaidRequest(paid_date=when, paid_amount=amount, bank_account_id=account.id, reference=reference)
    if isinstance(invoice, Invoice):
        verification = invoicing_service.pay_invoice(db, invoice, payment)
    else:
        verification = invoicing_service.pay_supplier_invoice(db, invoice, payment)
    out.step(
        "payment",
        "Betalning",
        _kr(verification.total_amount if amount is None else amount),
        [("Datum", when.isoformat()), ("Konto", f"{account.account_number} {account.name}")],
        edit=edit,
    )
    out.book(verification)
    return verification


def _do_payment(db: Session, out: Outcome, data: PaymentPayload) -> None:
    customer = data.invoice_kind == "customer"
    model = Invoice if customer else SupplierInvoice
    invoice = db.query(model).filter(model.id == data.invoice_id, model.company_id == out.company.id).first()
    if invoice is None:
        raise ProposalError(f"Fakturan med id {data.invoice_id} finns inte i företaget.")
    name = invoice.customer.name if customer else invoice.supplier.name
    number = f"{invoice.invoice_series}{invoice.invoice_number}" if customer else invoice.supplier_invoice_number
    if invoice.status == InvoiceStatus.CANCELLED:
        raise ProposalError(f"Faktura {number} är makulerad.")
    if invoice.payment_status == PaymentStatus.PAID:
        raise ProposalError(f"Faktura {number} är redan betald.")
    if invoice.status == InvoiceStatus.DRAFT:
        raise ProposalError(
            f"Faktura {number} är ett utkast. Den måste {'skickas' if customer else 'registreras'} först."
        )
    left = invoice.total_amount - invoice.paid_amount
    out.amount = data.amount or left
    verification = _pay(
        db, out, invoice, data.payment_date, out.amount, data.account_number, data.reference, edit="payment"
    )
    out.steps[-2]["facts"].insert(0, {"label": "Faktura", "value": f"{number}, {name}"})
    if data.amount is not None and data.amount < left:
        out.notes.append(f"Efter betalningen återstår {_kr(left - data.amount)}.")
    if data.amount is not None and data.amount > left:
        out.warnings.append(
            f"Det återstår bara {_kr(left)} att betala på fakturan. De {_kr(data.amount - left)} som är för mycket "
            f"bokförs som en {'skuld till kunden på 2420' if customer else 'fordran på leverantören på 1680'}."
        )
    out.title = f"Betalning {'från' if customer else 'till'} {name}, faktura {number}"
    out.when = data.payment_date
    _link_documents(db, out, EntityType.VERIFICATION, verification.id, AttachmentRole.RECEIPT)


def _do_expense(db: Session, out: Outcome, data: ExpensePayload) -> None:
    company = out.company
    year = _fiscal_year(db, company, data.expense_date)
    vat_account = None
    if data.vat_amount and company.is_vat_registered:
        vat_account = default_account_service.get_default_account(
            db, company.id, year.id, DefaultAccountType.VAT_INCOMING_25
        ) or _account(db, company, year, 2640)
    expense = Expense(
        company_id=company.id,
        employee_name=data.employee_name,
        expense_date=data.expense_date,
        description=data.description,
        amount=data.amount,
        vat_amount=data.vat_amount,
        expense_account_id=_account(db, company, year, data.expense_account_number).id,
        vat_account_id=vat_account.id if vat_account else None,
        status=ExpenseStatus.APPROVED,
        approved_date=datetime.utcnow(),
    )
    db.add(expense)
    db.flush()
    _link_documents(db, out, EntityType.EXPENSE, expense.id)
    out.step(
        "expense",
        "Utlägg",
        data.description,
        [
            ("Person", data.employee_name),
            ("Datum", data.expense_date.isoformat()),
            ("Belopp", _kr(data.amount)),
            ("Varav moms", _kr(data.vat_amount) if data.vat_amount else None),
        ],
        edit="expense",
        record=expense,
    )
    payable = _account(db, company, year, data.payable_account_number)
    verification = create_expense_verification(db, expense, payable.id)
    expense.verification_id = verification.id
    invoicing_service.copy_attachments_to_verification(db, EntityType.EXPENSE, expense.id, verification.id)
    out.title, out.when, out.amount = f"Utlägg: {data.description}", data.expense_date, data.amount
    out.book(verification)


def _do_reversal(db: Session, out: Outcome, data: ReversalPayload) -> None:
    original = (
        db.query(Verification)
        .filter(Verification.id == data.verification_id, Verification.company_id == out.company.id)
        .first()
    )
    if original is None:
        raise ProposalError(f"Verifikationen med id {data.verification_id} finns inte i företaget.")
    number = f"{original.series}{original.verification_number}"
    reversal = correction_service.reverse(
        db, original, out.user, transaction_date=data.transaction_date, description=data.description
    )
    db.refresh(reversal)
    out.book(reversal, title=f"Rättelse av {number}", edit="reversal")
    out.title, out.when, out.amount = f"Rättelse av {number}: {original.description}", reversal.transaction_date, None

    if data.replacement:
        verification = _verification(db, out, data.replacement, "Ny verifikation")
        # The receipt belongs to the event, so the corrected verification has it too
        invoicing_service.copy_attachments_to_verification(
            db, EntityType.VERIFICATION, original.id, verification.id, skip=out.attachment_ids
        )
        _link_documents(db, out, EntityType.VERIFICATION, verification.id)
    else:
        _link_documents(db, out, EntityType.VERIFICATION, reversal.id)

    for model, payment in ((Invoice, InvoicePayment), (SupplierInvoice, SupplierInvoicePayment)):
        by_payment = db.query(payment.id).filter(payment.verification_id == original.id).first()
        by_invoice = db.query(model.id).filter(model.invoice_verification_id == original.id).first()
        if by_payment or by_invoice:
            what = "betalning" if by_payment else "faktura"
            out.warnings.append(f"{number} hör till en {what}, som inte ändras under Fakturor när den rättas")


_EXECUTORS = {
    "verification": _do_verification,
    "supplier_invoice": _do_supplier_invoice,
    "customer_invoice": _do_customer_invoice,
    "payment": _do_payment,
    "expense": _do_expense,
    "reversal": _do_reversal,
}


# ---------------------------------------------------------------------------
# what the person is shown
# ---------------------------------------------------------------------------


def _amount(out: Outcome) -> Decimal:
    """What the event is about in kronor, without the VAT that only passes through a reverse charge."""
    if out.amount is not None:
        return Decimal(out.amount)
    total = ZERO
    for line in out.verifications[-1].transaction_lines:
        number = line.account.account_number
        total += line.debit if number != reverse_charge.INPUT_VAT else ZERO
        total -= line.credit if number == reverse_charge.BALANCING else ZERO
    return total


def _vat_lines(verifications: list[Verification]) -> list[vat_report_service.Line]:
    return [
        vat_report_service.Line(line.account.account_number, line.account.name, line.debit, line.credit, line.id)
        for verification in verifications
        for line in verification.transaction_lines
        if vat_report_service.box_for_account(line.account.account_number)
    ]


def _vat(out: Outcome, kind: str) -> dict | None:
    """The boxes of the momsdeklaration, for a purchase where the company accounts for the VAT itself."""
    declaration = vat_report_service.build_declaration(_vat_lines(out.verifications))
    if kind in ("verification", "reversal") and not any(v < 0 for b, v in declaration.boxes.items() if b != "49"):
        out.warnings += [text.rstrip(".") for text in declaration.warnings]
    if not REVERSE_CHARGE_BOXES & set(declaration.boxes):
        return None
    boxes = [
        {"box": box, "label": _BOX_TEXT[box], "amount": float(amount)}
        for box, amount in sorted(declaration.boxes.items())
        if box in _BOX_TEXT
    ]
    return {"boxes": boxes, "to_pay": float(declaration.boxes["49"])}


def _too_much_input_vat(out: Outcome) -> bool:
    for verification in out.verifications:
        vat = cost = ZERO
        for line in verification.transaction_lines:
            number = line.account.account_number
            if 2640 <= number <= 2649 and number not in (reverse_charge.INPUT_VAT, 2647):
                vat += line.debit
            elif number < 1500 or number >= 4000:
                cost += line.debit
        if vat and vat > cost / 4 + 1:
            return True
    return False


# Accounts where the same amount on about the same day means the same event
def _is_money(number: int) -> bool:
    return 1900 <= number <= 1999 or number in (2013, 2018, 2890, 2893)


def _duplicates(db: Session, out: Outcome) -> list[str]:
    new = [v.id for v in out.verifications]
    found: dict[int, Verification] = {}
    for verification in out.verifications:
        if verification.reverses_verification_id:
            continue
        for line in verification.transaction_lines:
            if not _is_money(line.account.account_number):
                continue
            query = (
                db.query(Verification)
                .join(TransactionLine, TransactionLine.verification_id == Verification.id)
                .join(Account, Account.id == TransactionLine.account_id)
                .filter(
                    Verification.company_id == out.company.id,
                    Verification.id.notin_(new),
                    Verification.transaction_date.between(
                        verification.transaction_date - timedelta(days=5),
                        verification.transaction_date + timedelta(days=5),
                    ),
                    Verification.reversed_by_verification_id.is_(None),
                    Verification.reverses_verification_id.is_(None),
                    Account.account_number == line.account.account_number,
                    TransactionLine.debit == line.debit,
                    TransactionLine.credit == line.credit,
                )
            )
            found |= {v.id: v for v in query}
    return [
        f"{v.series}{v.verification_number} {v.transaction_date.isoformat()}, {v.description}"
        for v in sorted(found.values(), key=lambda v: v.id)
    ]


def _used_documents(db: Session, out: Outcome) -> list[str]:
    """Verifications that already have one of the documents, other than those made now."""
    if not out.attachment_ids:
        return []
    rows = (
        db.query(Verification)
        .join(AttachmentLink, AttachmentLink.entity_id == Verification.id)
        .filter(
            AttachmentLink.entity_type == EntityType.VERIFICATION,
            AttachmentLink.attachment_id.in_(out.attachment_ids),
            Verification.id.notin_([v.id for v in out.verifications] or [0]),
            Verification.reversed_by_verification_id.is_(None),
        )
        .distinct()
    )
    return [f"{v.series}{v.verification_number}" for v in rows]


def _fingerprint(out: Outcome, content_hash: str, already_booked: list[str]) -> str:
    """Changes when the proposal or what would be booked does, or when it may have been booked meanwhile. Not with the
    numbers it would get, which depend on what came before."""
    booked = [
        [
            v.transaction_date.isoformat(),
            v.series,
            sorted(
                [row.account.account_number, f"{row.debit:.2f}", f"{row.credit:.2f}"] for row in v.transaction_lines
            ),
        ]
        for v in out.verifications
    ]
    steps = [[s["kind"], s["facts"]] for s in out.steps]
    return hashlib.sha256(
        json.dumps([content_hash, booked, steps, already_booked], ensure_ascii=False).encode()
    ).hexdigest()


def _preview(db: Session, out: Outcome, kind: str, payload: BaseModel) -> dict:
    vat = _vat(out, kind)
    if _too_much_input_vat(out):
        out.warnings.append("Momsen är mer än 25 % av kostnaden")
    if out.when and out.when > date.today():
        out.warnings.append(f"Datumet {out.when.isoformat()} har inte varit än")

    checks = [{"ok": True, "text": "Verifikationen är i balans"}] if out.verifications else []
    checks.append({"ok": True, "text": "Perioden är öppen"})
    duplicates = _duplicates(db, out)
    if duplicates:
        checks.append({"ok": False, "text": "Kan redan vara bokfört: " + "; ".join(duplicates[:3])})
    else:
        checks.append({"ok": True, "text": "Ingen dubblett hittades"})
    if out.attachment_ids:
        checks.append({"ok": True, "text": "Underlag finns"})
    elif kind in NEEDS_DOCUMENT:
        checks.append({"ok": False, "text": "Underlag saknas"})
    used = _used_documents(db, out)
    if used and kind != "reversal":
        checks.append({"ok": False, "text": f"Underlaget används redan av {', '.join(used)}"})
    checks += [{"ok": False, "text": text} for text in dict.fromkeys(out.warnings)]

    new_accounts = {row["account_number"] for step in out.steps for row in step.get("lines", []) if row["new_account"]}
    notes = list(dict.fromkeys(out.notes))
    if new_accounts and out.trial:
        count = "Ett konto" if len(new_accounts) == 1 else f"{len(new_accounts)} konton"
        notes.append(f"{count} läggs till i kontoplanen när förslaget godkänns.")
    return {
        "steps": out.steps,
        "vat": vat,
        "checks": checks,
        "notes": notes,
        "problem": None,
        "fingerprint": _fingerprint(out, _hash(kind, payload, out.attachment_ids), [*duplicates, *sorted(used)]),
    }


def _run(db: Session, company: Company, kind: str, payload: BaseModel, attachment_ids, user, *, trial, strict=False):
    out = Outcome(company=company, user=user, attachment_ids=list(attachment_ids), trial=trial, strict=strict)
    out.known_accounts = {i for (i,) in db.query(Account.id).filter(Account.company_id == company.id)}
    try:
        _EXECUTORS[kind](db, out, payload)
    except HTTPException as e:
        raise ProposalError(str(e.detail)) from e
    except (ValueError, ledger_service.PeriodLockedError) as e:
        raise ProposalError(str(e)) from e
    db.flush()
    return out, _preview(db, out, kind, payload)


@dataclass
class Trial:
    title: str
    summary: str
    when: date
    amount: Decimal
    preview: dict


def try_out(db: Session, company: Company, kind: str, payload, attachment_ids, user, *, strict=False) -> Trial:
    """What the proposal would do. Leaves nothing behind: the session is rolled back, so it must have no changes.

    Raises ProposalError if it cannot be carried out.
    """
    with audit_service.suppressed():
        try:
            out, preview = _run(db, company, kind, payload, attachment_ids, user, trial=True, strict=strict)
            titles = [step["title"] for step in out.steps]
            summary = ", ".join([titles[0], *(t[0].lower() + t[1:] for t in titles[1:])])
            return Trial(out.title[:300], summary[:300], out.when, _amount(out), preview)
        finally:
            db.rollback()


# ---------------------------------------------------------------------------
# the proposals themselves
# ---------------------------------------------------------------------------


def parse(kind: str, payload: dict) -> BaseModel:
    try:
        data = PAYLOADS[kind].model_validate(payload)
    except ValidationError as e:
        detail = [
            {
                "loc": ["payload", *error["loc"]],
                "msg": error["msg"].removeprefix("Value error, "),
                "type": error["type"],
            }
            for error in e.errors(include_url=False, include_context=False, include_input=False)
        ]
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail) from e
    if kind == "reversal" and data.transaction_date is None:
        # decided now, so that the date does not move until it is approved
        data.transaction_date = date.today()
    return data


def _check_documents(db: Session, company_id: int, attachment_ids: list[int]) -> list[int]:
    wanted = list(dict.fromkeys(attachment_ids))
    found = {
        i for (i,) in db.query(Attachment.id).filter(Attachment.id.in_(wanted), Attachment.company_id == company_id)
    }
    missing = [str(i) for i in wanted if i not in found]
    if missing:
        raise ProposalError(f"Underlag med id {', '.join(missing)} finns inte i företaget.")
    return wanted


def _hash(kind: str, payload: BaseModel, attachment_ids: list[int]) -> str:
    content = json.dumps([kind, payload.model_dump(mode="json"), sorted(attachment_ids)], sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()


def _pending(db: Session, company_id: int):
    return db.query(Proposal).filter(Proposal.company_id == company_id, Proposal.status == ProposalStatus.PENDING)


def _check_other_proposals(db: Session, company_id: int, kind: str, payload: BaseModel) -> None:
    """Two proposals for the same invoice would be approved one after the other without anyone noticing."""
    if kind not in ("supplier_invoice", "payment"):
        return
    for other in _pending(db, company_id).filter(Proposal.kind == kind):
        theirs = PAYLOADS[kind].model_validate_json(other.payload)
        if kind == "payment":
            same = (theirs.invoice_kind, theirs.invoice_id) == (payload.invoice_kind, payload.invoice_id)
        else:
            name = theirs.new_supplier and theirs.new_supplier.name.casefold()
            mine = payload.new_supplier and payload.new_supplier.name.casefold()
            same = (theirs.supplier_id, name) == (payload.supplier_id, mine) and (
                theirs.supplier_invoice_number.casefold() == payload.supplier_invoice_number.casefold()
            )
        if same:
            raise ProposalError(f"Förslag {other.id} gäller redan samma faktura. Dra tillbaka det först.")


def _store(proposal: Proposal, trial: Trial, payload: BaseModel, attachment_ids: list[int]) -> None:
    proposal.title, proposal.summary = trial.title, trial.summary
    proposal.transaction_date, proposal.amount = trial.when, trial.amount
    proposal.preview = json.dumps(trial.preview, ensure_ascii=False)
    proposal.payload = json.dumps(payload.model_dump(mode="json", exclude_none=True), ensure_ascii=False)
    proposal.content_hash = _hash(proposal.kind, payload, attachment_ids)
    proposal.documents = [ProposalAttachment(attachment_id=a, sort_order=n) for n, a in enumerate(attachment_ids)]


def create(
    db: Session, company: Company, kind: str, payload: dict, reason: str, attachment_ids: list[int], user: User
) -> tuple[Proposal, bool]:
    """Save a proposal that can be carried out. The same one again gives the one that is waiting (and False)."""
    company_id = company.id
    data = parse(kind, payload)
    documents = _check_documents(db, company_id, attachment_ids)
    again = _pending(db, company_id).filter(Proposal.content_hash == _hash(kind, data, documents)).first()
    if again:
        return again, False
    _check_other_proposals(db, company_id, kind, data)
    trial = try_out(db, company, kind, data, documents, user, strict=True)
    proposal = Proposal(company_id=company_id, kind=kind, reason=reason, created_by=user.id)
    _store(proposal, trial, data, documents)
    db.add(proposal)
    db.commit()
    return proposal, True


def _lock_waiting(db: Session, proposal_id: int) -> Proposal:
    """The proposal as it is now, locked until this is saved. 409 if somebody has decided already.

    Everyone who decides or changes goes through here, so that a proposal cannot be
    booked by one and withdrawn or changed by another at the same time.
    """
    proposal = db.query(Proposal).filter(Proposal.id == proposal_id).populate_existing().with_for_update().one()
    _waiting(proposal)
    return proposal


def _waiting(proposal: Proposal) -> None:
    if proposal.status != ProposalStatus.PENDING:
        done = {"approved": "godkänt", "rejected": "avslaget", "withdrawn": "tillbakadraget"}[proposal.status]
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Förslaget är redan {done}.")


def _company(db: Session, proposal: Proposal) -> Company:
    return db.query(Company).filter(Company.id == proposal.company_id).first()


def document_ids(proposal: Proposal) -> list[int]:
    return [d.attachment_id for d in proposal.documents]


def update(db: Session, proposal: Proposal, payload: dict | None, attachment_ids: list[int] | None, user: User):
    """A person changes the proposal before approving it. What the AI suggested is kept beside it."""
    _waiting(proposal)
    data = parse(proposal.kind, json.loads(proposal.payload) if payload is None else payload)
    documents = document_ids(proposal)
    if attachment_ids is not None:
        documents = _check_documents(db, proposal.company_id, attachment_ids)
    if data == PAYLOADS[proposal.kind].model_validate_json(proposal.payload) and documents == document_ids(proposal):
        return proposal  # opened and saved without a change
    seen = proposal.payload, document_ids(proposal)
    trial = try_out(db, _company(db, proposal), proposal.kind, data, documents, user)
    proposal = _lock_waiting(db, proposal.id)
    if (proposal.payload, document_ids(proposal)) != seen:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Någon annan har just ändrat förslaget. Läs igenom det igen."
        )
    before = proposal.payload
    _store(proposal, trial, data, documents)
    if proposal.payload != before and proposal.original_payload is None:
        proposal.original_payload = before
    proposal.edited_by, proposal.edited_at = user.id, datetime.utcnow()
    db.commit()
    return proposal


def current_preview(db: Session, proposal: Proposal, user: User) -> dict:
    """What approving would do now. The books may have changed since the proposal was made."""
    if proposal.status != ProposalStatus.PENDING:
        return json.loads(proposal.preview)
    data = PAYLOADS[proposal.kind].model_validate_json(proposal.payload)
    try:
        trial = try_out(db, _company(db, proposal), proposal.kind, data, document_ids(proposal), user)
    except ProposalError as e:
        return {**json.loads(proposal.preview), "problem": str(e)}
    return trial.preview


def approve(db: Session, proposal_id: int, user: User, fingerprint: str) -> Proposal:
    """Book it, as the person who approves. All of it or nothing."""
    changed = HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Förslaget ger inte längre samma bokföring som den du såg. Läs igenom det igen och godkänn sedan.",
    )
    proposal = _lock_waiting(db, proposal_id)
    # Before anything is read, so that the checks see what was booked a moment ago
    ledger_service.lock_books(db, proposal.company_id)
    data = PAYLOADS[proposal.kind].model_validate_json(proposal.payload)
    company = _company(db, proposal)
    try:
        out, preview = _run(db, company, proposal.kind, data, document_ids(proposal), user, trial=False)
        if preview["fingerprint"] != fingerprint:
            raise changed
    except Exception:
        db.rollback()
        raise
    proposal.status = ProposalStatus.APPROVED
    proposal.decided_by, proposal.decided_at = user.id, datetime.utcnow()
    proposal.preview = json.dumps(preview, ensure_ascii=False)
    numbers = ", ".join(f"{v.series}{v.verification_number}" for v in out.verifications) or "ingen verifikation"
    by = proposal.creator.full_name if proposal.creator else "okänd"
    audit_service.note(
        db,
        company_id=proposal.company_id,
        summary=f"Förslag {proposal.id} från {by} godkändes och bokfördes: {numbers}",
        table_name="proposals",
        record_id=proposal.id,
    )
    db.commit()
    return proposal


def close(db: Session, proposal: Proposal, new_status: str, user: User, note: str | None) -> Proposal:
    """Reject or withdraw."""
    proposal = _lock_waiting(db, proposal.id)
    proposal.status, proposal.decision_note = new_status, note
    proposal.decided_by, proposal.decided_at = user.id, datetime.utcnow()
    db.commit()
    return proposal


def counts(db: Session, company_id: int) -> dict[str, int]:
    rows = db.query(Proposal.status, func.count()).filter(Proposal.company_id == company_id).group_by(Proposal.status)
    found = dict(rows.all())
    return {s: found.get(s, 0) for s in ("pending", "approved", "rejected", "withdrawn")}


def pending_for_attachments(db: Session, attachment_ids: list[int]) -> dict[int, int]:
    """Attachment id -> the proposal that waits with it."""
    rows = (
        db.query(ProposalAttachment.attachment_id, Proposal.id)
        .join(Proposal, Proposal.id == ProposalAttachment.proposal_id)
        .filter(ProposalAttachment.attachment_id.in_(attachment_ids), Proposal.status == ProposalStatus.PENDING)
    )
    return dict(rows.all())
