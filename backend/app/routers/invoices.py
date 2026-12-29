from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user, verify_company_access
from app.models.attachment import Attachment, AttachmentLink, AttachmentRole, EntityType
from app.models.company import Company
from app.models.customer import Customer
from app.models.fiscal_year import FiscalYear
from app.models.invoice import Invoice, InvoiceStatus, PaymentStatus
from app.models.user import User
from app.schemas.attachment import AttachmentLinkCreate, EntityAttachmentItem
from app.schemas.invoice import InvoiceCreate, InvoiceListItem, InvoiceResponse, InvoiceUpdate, MarkPaidRequest
from app.services import invoicing_service
from app.services.attachment_service import ATTACHMENTS_DIR
from app.services.pdf_service import generate_invoice_pdf

router = APIRouter()


@router.post("/", response_model=InvoiceResponse, status_code=status.HTTP_201_CREATED)
async def create_invoice(
    invoice_data: InvoiceCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    """Create a new outgoing invoice"""
    # Verify user has access to this company
    await verify_company_access(invoice_data.company_id, current_user, db)

    invoice = invoicing_service.create_invoice(db, invoice_data)
    db.commit()
    db.refresh(invoice)
    return invoice


@router.get("/", response_model=list[InvoiceListItem])
async def list_invoices(
    company_id: int = Query(..., description="Company ID"),
    fiscal_year_id: int | None = Query(None, description="Filter by fiscal year"),
    customer_id: int | None = None,
    status: InvoiceStatus | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = Query(100, le=1000),
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List invoices with filtering"""
    # Verify user has access to this company
    await verify_company_access(company_id, current_user, db)

    query = (
        db.query(Invoice, Customer.name.label("customer_name"))
        .join(Customer, Invoice.customer_id == Customer.id)
        .filter(Invoice.company_id == company_id)
    )

    # Filter by fiscal year date range
    if fiscal_year_id:
        fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).first()
        if fiscal_year:
            query = query.filter(Invoice.invoice_date >= fiscal_year.start_date)
            query = query.filter(Invoice.invoice_date <= fiscal_year.end_date)

    if customer_id:
        query = query.filter(Invoice.customer_id == customer_id)
    if status:
        query = query.filter(Invoice.status == status)
    if start_date:
        query = query.filter(Invoice.invoice_date >= start_date)
    if end_date:
        query = query.filter(Invoice.invoice_date <= end_date)

    results = query.order_by(desc(Invoice.invoice_date), desc(Invoice.invoice_number)).limit(limit).offset(offset).all()

    return [
        InvoiceListItem(
            id=inv.id,
            invoice_number=inv.invoice_number,
            invoice_series=inv.invoice_series,
            invoice_date=inv.invoice_date,
            due_date=inv.due_date,
            customer_id=inv.customer_id,
            customer_name=customer_name,
            total_amount=inv.total_amount,
            status=inv.status,
            payment_status=inv.payment_status,
            paid_amount=inv.paid_amount,
        )
        for inv, customer_name in results
    ]


@router.get("/{invoice_id}", response_model=InvoiceResponse)
async def get_invoice(
    invoice_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    """Get a specific invoice"""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    # Verify user has access to this company
    await verify_company_access(invoice.company_id, current_user, db)

    return invoice


@router.patch("/{invoice_id}", response_model=InvoiceResponse)
async def update_invoice(
    invoice_id: int,
    invoice_update: InvoiceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Update an invoice"""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    # Verify user has access to this company
    await verify_company_access(invoice.company_id, current_user, db)

    if invoice.payment_status == PaymentStatus.PAID:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot modify paid invoice")

    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot modify cancelled invoice")

    update_data = invoice_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(invoice, field, value)

    db.commit()
    db.refresh(invoice)
    return invoice


@router.post("/{invoice_id}/send", response_model=InvoiceResponse)
async def send_invoice(
    invoice_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    """
    Mark invoice as sent and create automatic verification (accrual method only).

    Accrual method creates accounting entry:
        Debit:  1510 Kundfordringar
        Credit: 3xxx Revenue accounts
        Credit: 26xx VAT accounts

    Cash method: No verification is created - revenue is recognized on payment.
    """
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    # Verify user has access to this company
    await verify_company_access(invoice.company_id, current_user, db)

    invoicing_service.issue_invoice(db, invoice, current_user)
    db.commit()
    db.refresh(invoice)
    return invoice


@router.post("/{invoice_id}/mark-paid", response_model=InvoiceResponse)
async def mark_invoice_paid(
    invoice_id: int,
    payment: MarkPaidRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Mark invoice as paid and create payment verification.

    Accrual method:
        Debit:  1930 Bank account
        Credit: 1510 Customer receivables

    Cash method:
        Debit:  1930 Bank account
        Credit: 3xxx Revenue accounts (proportional)
        Credit: 26xx VAT accounts (proportional)
    """
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    # Verify user has access to this company
    await verify_company_access(invoice.company_id, current_user, db)

    invoicing_service.pay_invoice(db, invoice, payment)
    db.commit()
    db.refresh(invoice)
    return invoice


@router.get("/{invoice_id}/pdf")
async def download_invoice_pdf(
    invoice_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    """
    Download invoice as PDF

    Returns a professionally formatted Swedish invoice PDF.
    For ISSUED invoices, returns the archived (immutable) PDF.
    For DRAFT invoices, generates on-demand for preview.
    """
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    # Verify user has access to this company
    await verify_company_access(invoice.company_id, current_user, db)

    # ISSUED invoice: Return archived PDF (immutable snapshot)
    if invoice.status == InvoiceStatus.ISSUED:
        archived = invoicing_service.archived_pdf(db, invoice_id)
        if archived:
            file_path = ATTACHMENTS_DIR / archived.storage_filename
            if file_path.exists():
                return FileResponse(
                    path=str(file_path),
                    filename=archived.original_filename,
                    media_type="application/pdf",
                )

    # DRAFT or missing archived: Generate on-demand (preview)
    customer = db.query(Customer).filter(Customer.id == invoice.customer_id).first()
    company = db.query(Company).filter(Company.id == invoice.company_id).first()

    if not customer or not company:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to load invoice data")

    try:
        pdf_bytes = generate_invoice_pdf(invoice, customer, company)
        # Filename format: faktura_{companyId}_{number}_{YYYYMMDD}.pdf
        issue_date_str = invoice.invoice_date.strftime("%Y%m%d")
        filename = f"faktura_{invoice.company_id}_{invoice.invoice_number}_{issue_date_str}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to generate PDF: {str(e)}"
        ) from e


@router.post("/{invoice_id}/cancel", response_model=InvoiceResponse)
async def cancel_invoice(
    invoice_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    """
    Cancel an invoice.

    Can only cancel invoices that are:
    - In DRAFT status (no accounting impact)
    - In ISSUED status with UNPAID payment status

    Cannot cancel invoices that have received payments - these should be credited instead.
    """
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    # Verify user has access to this company
    await verify_company_access(invoice.company_id, current_user, db)

    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invoice is already cancelled")

    if invoice.payment_status != PaymentStatus.UNPAID:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot cancel invoice with payments. Create a credit note instead.",
        )

    # TODO: If invoice was ISSUED with accounting entries (accrual method),
    # we should create reversing entries. For now, just mark as cancelled.
    invoice.status = InvoiceStatus.CANCELLED

    db.commit()
    db.refresh(invoice)

    return invoice


@router.delete("/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_invoice(
    invoice_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    """Delete an invoice (only if draft or cancelled)"""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    # Verify user has access to this company
    await verify_company_access(invoice.company_id, current_user, db)

    if invoice.status not in [InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Can only delete draft or cancelled invoices")

    db.delete(invoice)
    db.commit()
    return None


# =============================================================================
# Attachment link endpoints
# =============================================================================


@router.post("/{invoice_id}/attachments", response_model=EntityAttachmentItem, status_code=status.HTTP_201_CREATED)
async def link_attachment(
    invoice_id: int,
    link_data: AttachmentLinkCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Link an attachment to an invoice"""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    await verify_company_access(invoice.company_id, current_user, db)

    # Check that fiscal year is open
    fiscal_year = (
        db.query(FiscalYear)
        .filter(
            FiscalYear.company_id == invoice.company_id,
            FiscalYear.start_date <= invoice.invoice_date,
            FiscalYear.end_date >= invoice.invoice_date,
        )
        .first()
    )
    if not fiscal_year or fiscal_year.is_closed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot modify attachments when fiscal year is closed",
        )

    # Verify attachment exists and belongs to same company
    attachment = db.query(Attachment).filter(Attachment.id == link_data.attachment_id).first()
    if not attachment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Attachment {link_data.attachment_id} not found"
        )

    if attachment.company_id != invoice.company_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Attachment belongs to different company")

    # Check if link already exists
    existing_link = (
        db.query(AttachmentLink)
        .filter(
            AttachmentLink.attachment_id == link_data.attachment_id,
            AttachmentLink.entity_type == EntityType.INVOICE,
            AttachmentLink.entity_id == invoice_id,
        )
        .first()
    )
    if existing_link:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Attachment already linked to this invoice")

    # Create link
    link = AttachmentLink(
        attachment_id=link_data.attachment_id,
        entity_type=EntityType.INVOICE,
        entity_id=invoice_id,
        role=link_data.role or AttachmentRole.ORIGINAL,
        sort_order=link_data.sort_order or 0,
    )
    db.add(link)
    db.commit()
    db.refresh(link)

    return EntityAttachmentItem(
        link_id=link.id,
        attachment_id=attachment.id,
        original_filename=attachment.original_filename,
        mime_type=attachment.mime_type,
        size_bytes=attachment.size_bytes,
        status=attachment.status,
        role=link.role,
        sort_order=link.sort_order,
        created_at=attachment.created_at,
    )


@router.get("/{invoice_id}/attachments", response_model=list[EntityAttachmentItem])
async def list_invoice_attachments(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List all attachments linked to an invoice"""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    await verify_company_access(invoice.company_id, current_user, db)

    links = (
        db.query(AttachmentLink)
        .filter(AttachmentLink.entity_type == EntityType.INVOICE, AttachmentLink.entity_id == invoice_id)
        .order_by(AttachmentLink.sort_order)
        .all()
    )

    result = []
    for link in links:
        attachment = db.query(Attachment).filter(Attachment.id == link.attachment_id).first()
        if attachment:
            result.append(
                EntityAttachmentItem(
                    link_id=link.id,
                    attachment_id=attachment.id,
                    original_filename=attachment.original_filename,
                    mime_type=attachment.mime_type,
                    size_bytes=attachment.size_bytes,
                    status=attachment.status,
                    role=link.role,
                    sort_order=link.sort_order,
                    created_at=attachment.created_at,
                )
            )

    return result


@router.delete("/{invoice_id}/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_attachment(
    invoice_id: int,
    attachment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Unlink an attachment from an invoice"""
    invoice = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Invoice {invoice_id} not found")

    await verify_company_access(invoice.company_id, current_user, db)

    # Check that fiscal year is open
    fiscal_year = (
        db.query(FiscalYear)
        .filter(
            FiscalYear.company_id == invoice.company_id,
            FiscalYear.start_date <= invoice.invoice_date,
            FiscalYear.end_date >= invoice.invoice_date,
        )
        .first()
    )
    if not fiscal_year or fiscal_year.is_closed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot modify attachments when fiscal year is closed",
        )

    link = (
        db.query(AttachmentLink)
        .filter(
            AttachmentLink.attachment_id == attachment_id,
            AttachmentLink.entity_type == EntityType.INVOICE,
            AttachmentLink.entity_id == invoice_id,
        )
        .first()
    )
    if not link:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not linked to this invoice")

    # ARCHIVED_PDF is ALWAYS immutable (Swedish bookkeeping law)
    if link.role == AttachmentRole.ARCHIVED_PDF:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot remove archived invoice PDF (bookkeeping law)",
        )

    db.delete(link)
    db.commit()
    return None
