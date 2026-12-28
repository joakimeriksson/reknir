import hashlib
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.models.attachment import Attachment, AttachmentStatus
from app.services.storage import ATTACHMENTS_DIR

# Storage configuration: see app.services.storage

# How each allowed kind of file begins. What a file is called says nothing about whether it can be read.
SIGNATURES = {
    b"%PDF-": "application/pdf",
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG": "image/png",
    b"GIF8": "image/gif",
}
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".gif"}

# Maximum file size (30 MB)
MAX_FILE_SIZE = 30 * 1024 * 1024


def generate_storage_filename(original_filename: str) -> str:
    """Generate unique storage filename using UUID"""
    ext = Path(original_filename).suffix.lower()
    return f"{uuid.uuid4()}{ext}"


def get_file_path(storage_filename: str) -> Path:
    """Get full path for a storage filename"""
    return ATTACHMENTS_DIR / storage_filename


async def save_file(file: UploadFile, storage_filename: str) -> tuple[int, str]:
    """
    Save uploaded file to storage.
    Returns (size_bytes, checksum_sha256)
    """
    file_path = get_file_path(storage_filename)

    # Read file content
    content = await file.read()
    size_bytes = len(content)

    # Check file size
    if size_bytes > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Filen är för stor. Högst {MAX_FILE_SIZE // (1024 * 1024)} MB.",
        )

    # Calculate checksum
    checksum = hashlib.sha256(content).hexdigest()

    # Save to disk
    with open(file_path, "wb") as f:
        f.write(content)

    return size_bytes, checksum


def delete_file(storage_filename: str) -> bool:
    """Delete file from storage. Returns True if deleted, False if not found."""
    file_path = get_file_path(storage_filename)
    if file_path.exists():
        file_path.unlink()
        return True
    return False


def file_exists(storage_filename: str) -> bool:
    """Check if file exists in storage"""
    return get_file_path(storage_filename).exists()


def validate_upload(file: UploadFile) -> str:
    """The MIME type of an uploaded receipt or invoice, from its content. 400 if it is empty or something else."""

    def refuse(reason: str) -> HTTPException:
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)

    if not file.filename or Path(file.filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise refuse("Filen måste vara en PDF, JPG, PNG eller GIF.")
    start = file.file.read(1024)
    file.file.seek(0)
    if not start:
        raise refuse("Filen är tom. Skicka den igen.")
    for signature, mime_type in SIGNATURES.items():
        # A PDF may have a few other bytes before it begins
        if start.startswith(signature) or (mime_type == "application/pdf" and signature in start):
            return mime_type
    raise refuse("Filen går inte att läsa som PDF, JPG, PNG eller GIF. Öppna den och spara den i något av formaten.")


async def store_upload(db: Session, company_id: int, file: UploadFile, user_id: int) -> Attachment:
    """Validate and save an uploaded file. It is not linked to anything yet. Does not commit."""
    mime_type = validate_upload(file)
    storage_filename = generate_storage_filename(file.filename)
    size_bytes, checksum = await save_file(file, storage_filename)
    attachment = Attachment(
        company_id=company_id,
        original_filename=file.filename,
        storage_filename=storage_filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        checksum_sha256=checksum,
        status=AttachmentStatus.UPLOADED,
        created_by=user_id,
    )
    db.add(attachment)
    db.flush()
    return attachment
