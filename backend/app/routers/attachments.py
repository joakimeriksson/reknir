import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import get_current_active_user, verify_company_access
from app.models.attachment import Attachment, AttachmentLink, EntityType
from app.models.expense import Expense
from app.models.fiscal_year import FiscalYear
from app.models.invoice import Invoice, SupplierInvoice
from app.models.user import User
from app.models.verification import Verification
from app.schemas.attachment import AttachmentListItem, AttachmentResponse
from app.services import attachment_service, audit_service, proposal_service

logger = logging.getLogger(__name__)
router = APIRouter()


def check_attachment_has_closed_fiscal_year_links(db: Session, attachment_id: int) -> bool:
    """
    Kontrollera om bilagan har länkar till entiteter i stängda räkenskapsår.
    Returnerar True om någon länk finns i stängt år.

    Används för att förhindra radering av bilagor som hör till bokförda
    transaktioner i stängda räkenskapsår (svensk bokföringslag).
    """
    links = db.query(AttachmentLink).filter(AttachmentLink.attachment_id == attachment_id).all()

    for link in links:
        if link.entity_type == EntityType.FISCAL_YEAR:
            fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == link.entity_id).first()
            if fiscal_year and fiscal_year.is_closed:
                return True

        elif link.entity_type == EntityType.VERIFICATION:
            verification = db.query(Verification).filter(Verification.id == link.entity_id).first()
            if verification:
                fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == verification.fiscal_year_id).first()
                if fiscal_year and fiscal_year.is_closed:
                    return True

        elif link.entity_type == EntityType.INVOICE:
            invoice = db.query(Invoice).filter(Invoice.id == link.entity_id).first()
            if invoice:
                fiscal_year = (
                    db.query(FiscalYear)
                    .filter(
                        FiscalYear.company_id == invoice.company_id,
                        FiscalYear.start_date <= invoice.invoice_date,
                        FiscalYear.end_date >= invoice.invoice_date,
                    )
                    .first()
                )
                if fiscal_year and fiscal_year.is_closed:
                    return True

        elif link.entity_type == EntityType.SUPPLIER_INVOICE:
            supplier_invoice = db.query(SupplierInvoice).filter(SupplierInvoice.id == link.entity_id).first()
            if supplier_invoice:
                fiscal_year = (
                    db.query(FiscalYear)
                    .filter(
                        FiscalYear.company_id == supplier_invoice.company_id,
                        FiscalYear.start_date <= supplier_invoice.invoice_date,
                        FiscalYear.end_date >= supplier_invoice.invoice_date,
                    )
                    .first()
                )
                if fiscal_year and fiscal_year.is_closed:
                    return True

        elif link.entity_type == EntityType.EXPENSE:
            expense = db.query(Expense).filter(Expense.id == link.entity_id).first()
            if expense:
                fiscal_year = (
                    db.query(FiscalYear)
                    .filter(
                        FiscalYear.company_id == expense.company_id,
                        FiscalYear.start_date <= expense.expense_date,
                        FiscalYear.end_date >= expense.expense_date,
                    )
                    .first()
                )
                if fiscal_year and fiscal_year.is_closed:
                    return True

    return False


@router.post("/", response_model=AttachmentResponse, status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    company_id: int = Query(..., description="Company ID"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Upload a new attachment.

    Creates an attachment record and saves the file to storage.
    The attachment is not linked to any entity yet - use the link endpoints on entities to do that.
    """
    logger.info(
        f"Upload attachment: company_id={company_id}, filename={file.filename}, content_type={file.content_type}"
    )

    # Verify company access
    await verify_company_access(company_id, current_user, db)

    attachment = await attachment_service.store_upload(db, company_id, file, current_user.id)
    db.commit()
    db.refresh(attachment)

    return attachment


@router.get("/", response_model=list[AttachmentListItem])
async def list_attachments(
    company_id: int = Query(..., description="Company ID"),
    limit: int = Query(100, le=1000),
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
    _: None = Depends(verify_company_access),
):
    """List attachments for a company."""
    attachments = (
        db.query(Attachment)
        .options(joinedload(Attachment.links))
        .filter(Attachment.company_id == company_id)
        .order_by(Attachment.created_at.desc(), Attachment.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    waiting = proposal_service.pending_for_attachments(db, [a.id for a in attachments])
    for attachment in attachments:
        attachment.proposal_id = waiting.get(attachment.id)

    return attachments


@router.get("/{attachment_id}", response_model=AttachmentResponse)
async def get_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get attachment metadata"""
    attachment = db.query(Attachment).filter(Attachment.id == attachment_id).first()
    if not attachment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Attachment {attachment_id} not found")

    # Verify access to attachment's company
    await verify_company_access(attachment.company_id, current_user, db)

    return attachment


@router.get("/{attachment_id}/content")
async def download_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Download attachment file content"""
    attachment, file_path = await _authorized_file(attachment_id, db, current_user)
    return FileResponse(
        path=str(file_path),
        filename=attachment.original_filename,
        media_type=attachment.mime_type,
    )


async def _authorized_file(attachment_id: int, db: Session, current_user: User) -> tuple[Attachment, Path]:
    attachment = db.query(Attachment).filter(Attachment.id == attachment_id).first()
    if not attachment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Attachment {attachment_id} not found")

    # Verify access to attachment's company
    await verify_company_access(attachment.company_id, current_user, db)

    # Check if file exists
    file_path = attachment_service.get_file_path(attachment.storage_filename)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment file not found on disk")

    return attachment, file_path


def _render_preview_page(file_path: Path, page: int) -> tuple[bytes, int]:
    import fitz

    try:
        with fitz.open(file_path) as document:
            if document.needs_pass:
                raise HTTPException(status_code=422, detail="PDF requires a password")
            if page > document.page_count:
                raise HTTPException(status_code=404, detail="PDF page not found")
            selected = document[page - 1]
            scale = 1800 / max(selected.rect.width, selected.rect.height, 1)
            image = selected.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
            return image.tobytes("png"), document.page_count
    except (fitz.FileDataError, ValueError, RuntimeError) as error:
        raise HTTPException(status_code=422, detail="Could not render PDF page") from error


@router.get("/{attachment_id}/preview")
async def preview_attachment(
    attachment_id: int,
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Render one authorized PDF page at a bounded size."""
    attachment, file_path = await _authorized_file(attachment_id, db, current_user)
    if attachment.mime_type != "application/pdf":
        raise HTTPException(status_code=415, detail="Preview expects a PDF")
    image, page_count = _render_preview_page(file_path, page)
    return Response(
        content=image,
        media_type="image/png",
        headers={"Cache-Control": "no-store", "X-PDF-Page-Count": str(page_count)},
    )


@router.delete("/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attachment(
    attachment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Delete an attachment.

    Can only delete attachments that are not linked to any entity.
    Use unlink endpoints on entities first if needed.
    """
    attachment = db.query(Attachment).filter(Attachment.id == attachment_id).first()
    if not attachment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Attachment {attachment_id} not found")

    # Verify access to attachment's company
    await verify_company_access(attachment.company_id, current_user, db)

    # Check if attachment is linked to any entity in a closed fiscal year
    if check_attachment_has_closed_fiscal_year_links(db, attachment_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kan ej radera bilaga som är länkad till entitet i stängt räkenskapsår",
        )

    # Check if attachment has any links
    link_count = db.query(AttachmentLink).filter(AttachmentLink.attachment_id == attachment_id).count()
    if link_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot delete attachment that is linked to {link_count} entities. Unlink first.",
        )

    waiting = proposal_service.pending_for_attachments(db, [attachment_id]).get(attachment_id)
    if waiting:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Underlaget hör till förslag {waiting}, som väntar på godkännande.",
        )

    # Delete file from storage
    attachment_service.delete_file(attachment.storage_filename)

    # Delete attachment record
    audit_service.note(
        db,
        company_id=attachment.company_id,
        table_name="attachments",
        record_id=attachment.id,
        summary=f"Bilaga raderad: {attachment.original_filename}",
    )
    db.delete(attachment)
    db.commit()

    return None
