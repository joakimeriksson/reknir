from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.attachment import AttachmentRole, AttachmentStatus, EntityType


class AttachmentResponse(BaseModel):
    """Response schema for attachment metadata"""

    id: int
    company_id: int
    original_filename: str
    storage_filename: str
    mime_type: str
    size_bytes: int
    checksum_sha256: str | None = None
    status: AttachmentStatus
    rejection_reason: str | None = None
    created_at: datetime
    created_by: int

    model_config = ConfigDict(from_attributes=True)


class AttachmentLinkItem(BaseModel):
    """Simplified link info for attachment lists"""

    entity_type: EntityType
    entity_id: int
    role: AttachmentRole

    model_config = ConfigDict(from_attributes=True)


class AttachmentListItem(BaseModel):
    """Simplified schema for attachment lists"""

    id: int
    original_filename: str
    mime_type: str
    size_bytes: int
    status: AttachmentStatus
    created_at: datetime
    links: list[AttachmentLinkItem] = []
    proposal_id: int | None = None  # a proposal that waits to be approved

    model_config = ConfigDict(from_attributes=True)


class AttachmentLinkCreate(BaseModel):
    """Schema for linking an attachment to an entity"""

    attachment_id: int
    role: AttachmentRole = AttachmentRole.ORIGINAL
    sort_order: int = 0


class AttachmentLinkResponse(BaseModel):
    """Response schema for attachment link with attachment details"""

    id: int
    attachment_id: int
    entity_type: EntityType
    entity_id: int
    role: AttachmentRole
    sort_order: int
    created_at: datetime

    # Include attachment details for convenience
    attachment: AttachmentListItem

    model_config = ConfigDict(from_attributes=True)


class AttachmentWithLinksResponse(AttachmentResponse):
    """Attachment response with links included"""

    links: list[AttachmentLinkResponse] = []

    model_config = ConfigDict(from_attributes=True)


class EntityAttachmentItem(BaseModel):
    """Attachment item when listing attachments for an entity"""

    link_id: int
    attachment_id: int
    role: AttachmentRole
    sort_order: int
    created_at: datetime

    # Attachment details
    original_filename: str
    mime_type: str
    size_bytes: int
    status: AttachmentStatus

    # Why it cannot be removed from the entity (text for the user), None if it can. Set when listing.
    removal_refused: str | None = None

    model_config = ConfigDict(from_attributes=True)
