"""Documents that belong to a whole fiscal year: the signed årsredovisning, the tax return,
bank statements at year end and minutes from the annual meeting.

They are ordinary attachments linked to the fiscal year; the link's role is the kind of document.
They usually arrive after the year is closed, so adding one is always allowed. Taking one away
from a closed year is for an administrator.
"""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user, verify_company_access
from app.models.attachment import Attachment, AttachmentLink, AttachmentRole, AttachmentStatus, EntityType
from app.models.fiscal_year import FiscalYear
from app.models.user import User
from app.schemas.attachment import EntityAttachmentItem
from app.services import attachment_service, audit_service

router = APIRouter()

DOCUMENT_KINDS = {
    AttachmentRole.ANNUAL_REPORT: "Årsredovisning",
    AttachmentRole.TAX_RETURN: "Inkomstdeklaration",
    AttachmentRole.YEAR_END_STATEMENT: "Årsbesked eller kontoutdrag",
    AttachmentRole.MEETING_MINUTES: "Protokoll",
    AttachmentRole.SUPPORTING: "Övrigt",
}

# How each allowed kind of file begins
SIGNATURES = {
    b"%PDF-": "application/pdf",
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG": "image/png",
    b"GIF8": "image/gif",
}


async def _get_year(fiscal_year_id: int, user: User, db: Session) -> FiscalYear:
    fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).first()
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Räkenskapsåret finns inte")
    await verify_company_access(fiscal_year.company_id, user, db)
    return fiscal_year


def _lock_year(db: Session, fiscal_year_id: int) -> FiscalYear:
    """Read the year again and hold it until the commit, so that it is not deleted or closed meanwhile
    and two uploads of the same file wait for each other. FOR NO KEY UPDATE lets bookkeeping go on."""
    fiscal_year = (
        db.query(FiscalYear)
        .filter(FiscalYear.id == fiscal_year_id)
        .populate_existing()
        .with_for_update(key_share=True)
        .first()
    )
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Räkenskapsåret finns inte")
    return fiscal_year


async def _content_type(file: UploadFile) -> str:
    """The MIME type from the content. On a closed year a user cannot remove a file that turns out to be unreadable."""
    start = await file.read(1024)
    await file.seek(0)
    if not start:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Filen är tom")
    for signature, mime_type in SIGNATURES.items():
        # A PDF may have a few other bytes before it begins
        if start.startswith(signature) or (mime_type == "application/pdf" and signature in start):
            return mime_type
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail="Filen går inte att läsa som PDF, JPG, PNG eller GIF"
    )


def _links(db: Session, fiscal_year_id: int):
    return (
        db.query(AttachmentLink, Attachment)
        .join(Attachment, AttachmentLink.attachment_id == Attachment.id)
        .filter(AttachmentLink.entity_type == EntityType.FISCAL_YEAR, AttachmentLink.entity_id == fiscal_year_id)
    )


def _item(link: AttachmentLink, attachment: Attachment) -> EntityAttachmentItem:
    return EntityAttachmentItem(
        link_id=link.id,
        attachment_id=attachment.id,
        role=link.role,
        sort_order=link.sort_order,
        created_at=link.created_at,
        original_filename=attachment.original_filename,
        mime_type=attachment.mime_type,
        size_bytes=attachment.size_bytes,
        status=attachment.status,
    )


@router.get("/{fiscal_year_id}/documents", response_model=list[EntityAttachmentItem])
async def list_documents(
    fiscal_year_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """The documents saved for a fiscal year, oldest first."""
    await _get_year(fiscal_year_id, current_user, db)
    return [_item(link, attachment) for link, attachment in _links(db, fiscal_year_id).order_by(AttachmentLink.id)]


@router.post("/{fiscal_year_id}/documents", response_model=EntityAttachmentItem, status_code=status.HTTP_201_CREATED)
async def add_document(
    fiscal_year_id: int,
    kind: AttachmentRole = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Upload a document to a fiscal year. Works for closed years too."""
    await _get_year(fiscal_year_id, current_user, db)
    if kind not in DOCUMENT_KINDS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Okänd dokumenttyp")

    attachment_service.validate_upload(file)
    mime_type = await _content_type(file)
    storage_filename = attachment_service.generate_storage_filename(file.filename)
    try:
        size_bytes, checksum = await attachment_service.save_file(file, storage_filename)
        fiscal_year = _lock_year(db, fiscal_year_id)
        if _links(db, fiscal_year_id).filter(Attachment.checksum_sha256 == checksum).first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Filen finns redan bland dokumenten för {fiscal_year.label}",
            )
        attachment = Attachment(
            company_id=fiscal_year.company_id,
            original_filename=file.filename,
            storage_filename=storage_filename,
            mime_type=mime_type,
            size_bytes=size_bytes,
            checksum_sha256=checksum,
            status=AttachmentStatus.UPLOADED,
            created_by=current_user.id,
        )
        db.add(attachment)
        db.flush()
        link = AttachmentLink(
            attachment_id=attachment.id, entity_type=EntityType.FISCAL_YEAR, entity_id=fiscal_year.id, role=kind
        )
        db.add(link)
        db.flush()
        audit_service.note(
            db,
            company_id=fiscal_year.company_id,
            table_name="fiscal_years",
            record_id=fiscal_year.id,
            summary=f"Dokument tillagt för {fiscal_year.label}: {DOCUMENT_KINDS[kind]} ({attachment.original_filename})",
        )
        db.commit()
    except Exception:
        db.rollback()
        attachment_service.delete_file(storage_filename)
        raise
    return _item(link, attachment)


@router.delete("/{fiscal_year_id}/documents/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_document(
    fiscal_year_id: int,
    attachment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Take a document off a fiscal year. The file itself stays among the company's attachments."""
    await _get_year(fiscal_year_id, current_user, db)
    fiscal_year = _lock_year(db, fiscal_year_id)
    if fiscal_year.is_closed and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"{fiscal_year.label} är stängt. Bara en administratör kan ta bort dokument från ett stängt år.",
        )
    row = _links(db, fiscal_year_id).filter(Attachment.id == attachment_id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dokumentet finns inte på räkenskapsåret")
    link, attachment = row
    audit_service.note(
        db,
        company_id=fiscal_year.company_id,
        table_name="fiscal_years",
        record_id=fiscal_year.id,
        summary=(
            f"Dokument borttaget från {fiscal_year.label}: "
            f"{DOCUMENT_KINDS.get(link.role, 'Övrigt')} ({attachment.original_filename})"
        ),
    )
    db.delete(link)
    db.commit()
