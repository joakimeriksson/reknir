"""One-time links for uploading a receipt without logging in.

An AI that has a receipt cannot send it through its MCP connection. It asks for a
link here and either uploads the file itself or gives the link to the user, who can
take a photo with the phone. A link is for one file, one company and a short time,
and it shows nothing but the name of the company.
"""

import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user, verify_company_access
from app.models.proposal import UploadLink
from app.models.user import User
from app.schemas.proposal import UploadedFile, UploadLinkCreate, UploadLinkInfo, UploadLinkResponse
from app.services import attachment_service, audit_service

router = APIRouter()

VALID_FOR = timedelta(minutes=15)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _open_link(db: Session, token: str) -> UploadLink:
    link = (
        db.query(UploadLink)
        .filter(
            UploadLink.token_hash == _hash(token),
            UploadLink.used_at.is_(None),
            UploadLink.expires_at > datetime.utcnow(),
        )
        .first()
    )
    if link is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Länken är redan använd eller för gammal. Be om en ny.",
        )
    return link


@router.post("/", response_model=UploadLinkResponse, status_code=status.HTTP_201_CREATED)
async def create_upload_link(
    body: UploadLinkCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    await verify_company_access(body.company_id, current_user, db)
    token = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    db.query(UploadLink).filter(UploadLink.expires_at < now - timedelta(days=30)).delete(synchronize_session=False)
    link = UploadLink(
        company_id=body.company_id,
        token_hash=_hash(token),
        created_by=current_user.id,
        created_at=now,
        expires_at=now + VALID_FOR,
    )
    db.add(link)
    db.commit()
    return UploadLinkResponse(token=token, expires_at=link.expires_at)


@router.get("/{token}", response_model=UploadLinkInfo)
def get_upload_link(token: str, db: Session = Depends(get_db)):
    link = _open_link(db, token)
    return UploadLinkInfo(company_name=link.company.name, expires_at=link.expires_at)


@router.post("/{token}", response_model=UploadedFile, status_code=status.HTTP_201_CREATED)
async def upload_with_link(token: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    link = _open_link(db, token)
    attachment_service.validate_upload(file)  # a wrong file does not use up the link
    # Taken before the file is saved, so that two uploads at once cannot share the link
    taken = (
        db.query(UploadLink)
        .filter(UploadLink.id == link.id, UploadLink.used_at.is_(None))
        .update({UploadLink.used_at: datetime.utcnow()}, synchronize_session=False)
    )
    if not taken:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Länken är redan använd. Be om en ny.")
    attachment = await attachment_service.store_upload(db, link.company_id, file, link.created_by)
    link.attachment_id = attachment.id
    audit_service.note(
        db,
        company_id=link.company_id,
        summary=f"Underlaget {attachment.original_filename} laddades upp med en engångslänk",
        table_name="attachments",
        record_id=attachment.id,
    )
    db.commit()
    return UploadedFile(attachment_id=attachment.id, original_filename=attachment.original_filename)
