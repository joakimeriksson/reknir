"""Invoices from draft to paid: what the web pages do, and what an approved proposal does.

Nothing here commits. The caller does, so that everything in one step is saved or
nothing is, and so that a proposal can be tried out and rolled back.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException, status
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.models.attachment import Attachment, AttachmentLink, AttachmentRole, AttachmentStatus, EntityType
from app.models.company import AccountingBasis, Company, PaymentType
from app.models.customer import Customer, Supplier
from app.models.invoice import (
    Invoice,
    InvoiceLine,
    InvoicePayment,
    InvoiceStatus,
    PaymentStatus,
    SupplierInvoice,
    SupplierInvoiceLine,
    SupplierInvoicePayment,
)
from app.models.user import User
from app.models.verification import Verification
from app.schemas.invoice import InvoiceCreate, MarkPaidRequest, SupplierInvoiceCreate
from app.services import correction_service, ledger_service, reverse_charge
from app.services.attachment_service import ATTACHMENTS_DIR
from app.services.invoice_service import (
    NOT_VAT_REGISTERED,
    ORE,
    create_invoice_payment_verification,
    create_invoice_verification,
    create_supplier_invoice_payment_verification,
    create_supplier_invoice_verification,
)
from app.services.pdf_service import format_sek, generate_invoice_pdf

ZERO = Decimal("0")


def _saved(db: Session, record):
    """The record as the database has it, with amounts rounded to öre and defaults filled in."""
    db.flush()
    db.expire_all()
    return record


def _amounts(line) -> dict:
    net = line.quantity * line.unit_price
    vat = net * (line.vat_rate / 100)
    return {**line.model_dump(), "net_amount": net, "vat_amount": vat, "total_amount": net + vat}


# ---------------------------------------------------------------------------
# customer invoices
# ---------------------------------------------------------------------------


def archived_pdf(db: Session, invoice_id: int) -> Attachment | None:
    """The PDF that was archived when the invoice was issued."""
    return (
        db.query(Attachment)
        .join(AttachmentLink, AttachmentLink.attachment_id == Attachment.id)
        .filter(
            AttachmentLink.entity_type == EntityType.INVOICE,
            AttachmentLink.entity_id == invoice_id,
            AttachmentLink.role == AttachmentRole.ARCHIVED_PDF,
        )
        .first()
    )


def _check_payment_details(company: Company) -> None:
    """An invoice without a way to pay it cannot be issued."""
    missing = None
    if not company.payment_type:
        missing = "Betalningsuppgifter saknas. Ange betalningstyp i företagsinställningarna innan du skapar fakturor."
    elif company.payment_type == PaymentType.BANKGIRO and not company.bankgiro_number:
        missing = "Bankgironummer saknas. Ange bankgironummer i företagsinställningarna."
    elif company.payment_type == PaymentType.PLUSGIRO and not company.plusgiro_number:
        missing = "Plusgironummer saknas. Ange plusgironummer i företagsinställningarna."
    elif company.payment_type == PaymentType.BANK_ACCOUNT and not (company.clearing_number and company.account_number):
        missing = "Clearingnummer och kontonummer saknas. Ange båda i företagsinställningarna."
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=missing)


def create_invoice(db: Session, data: InvoiceCreate) -> Invoice:
    """A draft, numbered next in its series, with the company's payment details as they are now."""
    company = db.query(Company).filter(Company.id == data.company_id).first()
    _check_payment_details(company)

    lines = [_amounts(line) for line in data.invoice_lines]
    net = sum((line["net_amount"] for line in lines), ZERO)
    vat = sum((line["vat_amount"] for line in lines), ZERO)
    if vat and not company.is_vat_registered:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=NOT_VAT_REGISTERED)

    ledger_service.lock_books(db, data.company_id)
    last_number = (
        db.query(func.max(Invoice.invoice_number))
        .filter(Invoice.company_id == data.company_id, Invoice.invoice_series == data.invoice_series)
        .scalar()
    )
    invoice = Invoice(
        **data.model_dump(exclude={"invoice_lines"}),
        invoice_number=(last_number or 0) + 1,
        total_amount=net + vat,
        vat_amount=vat,
        net_amount=net,
        status=InvoiceStatus.DRAFT,
        payment_type=company.payment_type,
        bankgiro_number=company.bankgiro_number,
        plusgiro_number=company.plusgiro_number,
        clearing_number=company.clearing_number,
        account_number=company.account_number,
        iban=company.iban,
        bic=company.bic,
    )
    db.add(invoice)
    db.flush()
    db.add_all(InvoiceLine(invoice_id=invoice.id, **line) for line in lines)
    return _saved(db, invoice)


def _archive_pdf(db: Session, invoice: Invoice, company: Company, user: User) -> Attachment:
    """The invoice as it was sent, kept unchanged for the bookkeeping."""
    customer = db.query(Customer).filter(Customer.id == invoice.customer_id).first()
    pdf = generate_invoice_pdf(invoice, customer, company)
    storage_filename = f"{uuid.uuid4()}.pdf"
    (ATTACHMENTS_DIR / storage_filename).write_bytes(pdf)
    attachment = Attachment(
        company_id=invoice.company_id,
        # sortable, no sensitive data
        original_filename=f"faktura_{invoice.company_id}_{invoice.invoice_number}_{invoice.invoice_date:%Y%m%d}.pdf",
        storage_filename=storage_filename,
        mime_type="application/pdf",
        size_bytes=len(pdf),
        checksum_sha256=hashlib.sha256(pdf).hexdigest(),
        status=AttachmentStatus.READY,
        created_by=user.id,
    )
    db.add(attachment)
    db.flush()
    return attachment


def _link_archived_pdf(db: Session, attachment: Attachment, entity_type: EntityType, entity_id: int) -> None:
    db.add(
        AttachmentLink(
            attachment_id=attachment.id,
            entity_type=entity_type,
            entity_id=entity_id,
            role=AttachmentRole.ARCHIVED_PDF,
            sort_order=0,
        )
    )


def issue_invoice(db: Session, invoice: Invoice, user: User, archive_pdf: bool = True) -> Verification | None:
    """Mark a draft as sent and archive its PDF. Faktureringsmetoden books it now, kontantmetoden when it is paid."""
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invoice is not in draft status")
    company = db.query(Company).filter(Company.id == invoice.company_id).first()
    # A draft may be older than the rule in create_invoice, or than a change of registration
    if invoice.vat_amount and not company.is_vat_registered:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=NOT_VAT_REGISTERED)

    # Update status BEFORE generating PDF so it shows correct status
    invoice.status = InvoiceStatus.ISSUED
    invoice.sent_at = datetime.now()
    # Book first: a PDF is a file on disk, and would be left there if the booking is refused
    verification = None
    if company.accounting_basis == AccountingBasis.ACCRUAL:
        verification = create_invoice_verification(db, invoice)
        invoice.invoice_verification_id = verification.id
    if archive_pdf:
        pdf = _archive_pdf(db, invoice, company, user)
        _link_archived_pdf(db, pdf, EntityType.INVOICE, invoice.id)
        if verification:  # bokföringsunderlag
            _link_archived_pdf(db, pdf, EntityType.VERIFICATION, verification.id)
    db.flush()
    return verification


def _payment_amount(invoice: Invoice | SupplierInvoice, payment: MarkPaidRequest) -> Decimal:
    """What was paid, as the bank has it: also more than what is left on the invoice."""
    if payment.paid_amount is None:
        return invoice.total_amount - invoice.paid_amount
    amount = payment.paid_amount.quantize(ORE, rounding=ROUND_HALF_UP)
    if amount <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Beloppet måste vara större än noll")
    return amount


def _note_payment(invoice: Invoice | SupplierInvoice, payment: MarkPaidRequest, amount: Decimal, verification) -> None:
    """The payment on the invoice itself. The status stays as issued."""
    invoice.paid_amount += amount
    invoice.paid_date = payment.paid_date
    invoice.payment_verification_id = verification.id
    paid = invoice.paid_amount >= invoice.total_amount
    invoice.payment_status = PaymentStatus.PAID if paid else PaymentStatus.PARTIALLY_PAID


def _check_payable(invoice: Invoice | SupplierInvoice) -> None:
    if invoice.payment_status == PaymentStatus.PAID:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invoice is already paid")
    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot pay cancelled invoice")


def cancel(db: Session, invoice: Invoice | SupplierInvoice, user: User | None) -> Verification | None:
    """Cancel an invoice that nothing has been paid on. If it is booked, the verification is reversed.

    Returns the reversal, or None when there was nothing to reverse: a draft, an invoice that the
    cash method books when it is paid, or a verification that someone has already reversed.
    """
    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Fakturan är redan makulerad")
    if invoice.payment_status != PaymentStatus.UNPAID:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="En faktura med betalningar kan inte makuleras"
        )
    reversal = None
    booked = db.get(Verification, invoice.invoice_verification_id) if invoice.invoice_verification_id else None
    if booked is not None and booked.reversed_by_verification_id is None:
        try:
            reversal = correction_service.reverse(db, booked, user)
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"Fakturan kan inte makuleras: {e}"
            ) from e
    invoice.status = InvoiceStatus.CANCELLED
    db.flush()
    return reversal


def pay_invoice(db: Session, invoice: Invoice, payment: MarkPaidRequest) -> Verification:
    """Book a payment from the customer, the whole rest if no amount is given."""
    _check_payable(invoice)
    if invoice.status == InvoiceStatus.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fakturan måste vara färdigställd innan betalning kan registreras",
        )
    company = db.query(Company).filter(Company.id == invoice.company_id).first()
    amount = _payment_amount(invoice, payment)
    verification = create_invoice_payment_verification(
        db, invoice, payment.paid_date, amount, payment.bank_account_id, company.accounting_basis
    )
    link_underlag(db, invoice, verification.id)
    db.add(
        InvoicePayment(
            invoice_id=invoice.id,
            payment_date=payment.paid_date,
            amount=amount,
            verification_id=verification.id,
            bank_account_id=payment.bank_account_id,
            reference=payment.reference,
            notes=payment.notes,
        )
    )
    _note_payment(invoice, payment, amount, verification)
    db.flush()
    return verification


# ---------------------------------------------------------------------------
# supplier invoices
# ---------------------------------------------------------------------------


def copy_attachments_to_verification(
    db: Session, entity_type: EntityType, entity_id: int, verification_id: int, skip: Iterable[int] = ()
) -> None:
    """What belongs to an invoice or an expense is also the underlag of its verification."""
    links = (
        db.query(AttachmentLink)
        .filter(
            AttachmentLink.entity_type == entity_type,
            AttachmentLink.entity_id == entity_id,
            AttachmentLink.attachment_id.notin_(list(skip)),
        )
        .all()
    )
    for link in links:
        link_to_verification(db, link, verification_id)


def link_to_verification(db: Session, link: AttachmentLink, verification_id: int) -> None:
    """Put what is linked to an invoice or an expense on a verification too, unless it is already there."""
    on_verification = {
        "attachment_id": link.attachment_id,
        "entity_type": EntityType.VERIFICATION,
        "entity_id": verification_id,
    }
    if db.query(AttachmentLink.id).filter_by(**on_verification).first() is None:
        db.add(AttachmentLink(**on_verification, role=AttachmentRole.ORIGINAL, sort_order=link.sort_order))
    db.flush()


def link_underlag(db: Session, invoice: Invoice | SupplierInvoice, verification_id: int) -> None:
    """Put the invoice itself on a verification that books it: our own PDF, or the files from the supplier."""
    if isinstance(invoice, SupplierInvoice):
        copy_attachments_to_verification(db, EntityType.SUPPLIER_INVOICE, invoice.id, verification_id)
    elif pdf := archived_pdf(db, invoice.id):
        _link_archived_pdf(db, pdf, EntityType.VERIFICATION, verification_id)


def verifications_with_underlag(invoice: Invoice | SupplierInvoice) -> set[int]:
    """The verifications that the documents of an invoice belong to: the one that books the invoice, and with the
    cash method its payments."""
    ids = {invoice.invoice_verification_id}
    if invoice.company.accounting_basis == AccountingBasis.CASH:
        ids |= {payment.verification_id for payment in invoice.payments}
    return ids - {None}


def removal_refused(db: Session, link: AttachmentLink, verification_ids: Iterable[int | None]) -> str | None:
    """Why a file cannot be removed from what these verifications book, as a text for the user. None if it can.

    Underlag is räkenskapsinformation and stays once the period is locked. Adding is still allowed then.
    """
    if link.role == AttachmentRole.ARCHIVED_PDF:
        return "Det här är fakturan som den skickades till kunden. Den är underlag i bokföringen och kan inte tas bort."
    for verification in db.query(Verification).filter(Verification.id.in_(set(verification_ids) - {None})):
        if verification.fiscal_year.is_closed:
            return "Räkenskapsåret är stängt. Då kan underlag inte tas bort."
        through = ledger_service.locked_through(db, verification.company_id)
        if through and verification.transaction_date <= through:
            return (
                f"Bokföringen är låst till och med {through}. Underlag i en låst period kan inte tas bort, men du kan "
                "lägga till rätt fil bredvid. Måste filen bort kan en administratör flytta låset bakåt."
            )
    return None


def unlink(db: Session, link: AttachmentLink, verification_ids: Iterable[int | None]) -> None:
    refused = removal_refused(db, link, verification_ids)
    if refused:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=refused)
    db.delete(link)


def find_duplicate_supplier_invoice(db: Session, supplier: Supplier, invoice_number: str) -> SupplierInvoice | None:
    """An invoice from the same supplier with the same number. Cancelled ones do not count."""
    return (
        db.query(SupplierInvoice)
        .filter(
            SupplierInvoice.supplier_id == supplier.id,
            func.lower(func.trim(SupplierInvoice.supplier_invoice_number)) == invoice_number.strip().lower(),
            SupplierInvoice.status != InvoiceStatus.CANCELLED,
        )
        .order_by(SupplierInvoice.id)
        .first()
    )


def _check_eu_purchase(company: Company, data: SupplierInvoiceCreate) -> None:
    if not company.is_vat_registered:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Företaget är inte momsregistrerat, så det räknar inte ut moms på köp från EU. Registrera fakturan med "
                "svensk moms, så blir hela beloppet en kostnad. Den som köper tjänster från ett annat EU-land behöver "
                "momsregistrera sig."
            ),
        )
    if any(line.vat_rate not in reverse_charge.RATES for line in data.supplier_invoice_lines):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Ange den svenska momssatsen för varan eller tjänsten (25, 12 eller 6 %), även om säljaren inte har "
                "tagit ut någon moms. Reknir räknar ut momsen."
            ),
        )


def create_supplier_invoice(db: Session, data: SupplierInvoiceCreate) -> SupplierInvoice:
    """A draft. 409 if the supplier already has an invoice with the same number, unless ``allow_duplicate``."""
    supplier = (
        db.query(Supplier).filter(Supplier.id == data.supplier_id, Supplier.company_id == data.company_id).first()
    )
    if not supplier:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Leverantören finns inte i företaget")

    if not data.allow_duplicate:
        duplicate = find_duplicate_supplier_invoice(db, supplier, data.supplier_invoice_number)
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Faktura {duplicate.supplier_invoice_number} från {supplier.name} finns redan "
                    f"(löpnummer {duplicate.our_invoice_number}, fakturadatum {duplicate.invoice_date.isoformat()}, "
                    f"{format_sek(duplicate.total_amount)} kr)."
                ),
            )

    lines = [_amounts(line) for line in data.supplier_invoice_lines]
    if reverse_charge.is_eu(data.vat_type):
        _check_eu_purchase(db.query(Company).filter(Company.id == data.company_id).first(), data)
        # The rate is what the buyer calculates with; the seller charges no VAT
        for line in lines:
            line.update(vat_amount=ZERO, total_amount=line["net_amount"])
    net = sum((line["net_amount"] for line in lines), ZERO)
    vat = sum((line["vat_amount"] for line in lines), ZERO)

    ledger_service.lock_books(db, data.company_id)
    last = (
        db.query(SupplierInvoice)
        .filter(SupplierInvoice.company_id == data.company_id)
        .order_by(desc(SupplierInvoice.our_invoice_number))
        .first()
    )
    invoice = SupplierInvoice(
        **data.model_dump(exclude={"supplier_invoice_lines", "allow_duplicate"}),
        our_invoice_number=(last.our_invoice_number + 1) if last and last.our_invoice_number else 1,
        total_amount=net + vat,
        vat_amount=vat,
        net_amount=net,
        status=InvoiceStatus.DRAFT,
    )
    db.add(invoice)
    db.flush()
    db.add_all(SupplierInvoiceLine(supplier_invoice_id=invoice.id, **line) for line in lines)
    return _saved(db, invoice)


def register_supplier_invoice(db: Session, invoice: SupplierInvoice) -> Verification | None:
    """Post a draft. Faktureringsmetoden books it now, kontantmetoden when it is paid."""
    if invoice.status != InvoiceStatus.DRAFT:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invoice is not in draft status")
    verification = None
    if invoice.company.accounting_basis == AccountingBasis.ACCRUAL:
        verification = create_supplier_invoice_verification(db, invoice)
        invoice.invoice_verification_id = verification.id
        link_underlag(db, invoice, verification.id)
    invoice.status = InvoiceStatus.ISSUED
    db.flush()
    return verification


def pay_supplier_invoice(db: Session, invoice: SupplierInvoice, payment: MarkPaidRequest) -> Verification:
    """Book a payment to the supplier, the whole rest if no amount is given. A draft is registered first."""
    _check_payable(invoice)
    if invoice.status == InvoiceStatus.DRAFT:
        register_supplier_invoice(db, invoice)
    basis = invoice.company.accounting_basis
    amount = _payment_amount(invoice, payment)
    verification = create_supplier_invoice_payment_verification(
        db, invoice, payment.paid_date, amount, payment.bank_account_id, basis
    )
    if basis == AccountingBasis.CASH:
        link_underlag(db, invoice, verification.id)
    db.add(
        SupplierInvoicePayment(
            supplier_invoice_id=invoice.id,
            payment_date=payment.paid_date,
            amount=amount,
            verification_id=verification.id,
            bank_account_id=payment.bank_account_id,
            reference=payment.reference,
            notes=payment.notes,
        )
    )
    _note_payment(invoice, payment, amount, verification)
    db.flush()
    return verification
