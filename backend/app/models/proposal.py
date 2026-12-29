"""What an AI suggests, waiting for a person to approve it, and the links it hands out for uploading receipts."""

from datetime import datetime

from sqlalchemy import Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import relationship

from app.database import Base


class ProposalStatus:
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"  # taken back by the one who made it


class Proposal(Base):
    """
    A suggested booking (Förslag)

    Nothing here is bookkeeping. ``payload`` says what is to be done, with account
    numbers instead of ids, and is carried out by proposal_service when a person
    approves it.
    """

    __tablename__ = "proposals"
    __table_args__ = (Index("ix_proposals_company_status", "company_id", "status"),)

    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(30), nullable=False)  # see schemas.proposal.PAYLOADS
    status = Column(String(20), nullable=False, default=ProposalStatus.PENDING)

    # For the list
    title = Column(String(300), nullable=False)
    summary = Column(String(300), nullable=False)
    transaction_date = Column(Date, nullable=False)
    amount = Column(Numeric(15, 2), nullable=False)

    reason = Column(Text, nullable=False)  # why, in the words of the AI
    payload = Column(Text, nullable=False)  # JSON
    original_payload = Column(Text, nullable=True)  # JSON, as it was before a person changed it
    content_hash = Column(String(64), nullable=False)  # the same proposal twice is one proposal
    # JSON: the steps and the checks. Pending: from when it was saved. Approved: what was booked.
    preview = Column(Text, nullable=False)

    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    edited_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    edited_at = Column(DateTime, nullable=True)
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)

    creator = relationship("User", foreign_keys=[created_by])
    editor = relationship("User", foreign_keys=[edited_by])
    decider = relationship("User", foreign_keys=[decided_by])
    documents = relationship(
        "ProposalAttachment",
        order_by="ProposalAttachment.sort_order",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ProposalAttachment(Base):
    """A receipt or invoice that belongs to a proposal, and to the verification once it is approved."""

    __tablename__ = "proposal_attachments"

    proposal_id = Column(Integer, ForeignKey("proposals.id", ondelete="CASCADE"), primary_key=True)
    attachment_id = Column(Integer, ForeignKey("attachments.id", ondelete="CASCADE"), primary_key=True, index=True)
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")

    attachment = relationship("Attachment")


class UploadLink(Base):
    """Lets whoever has the link upload one file to one company, once and for a short time.

    An AI cannot send a file through its connection, so it passes this on instead.
    """

    __tablename__ = "upload_links"

    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    attachment_id = Column(Integer, ForeignKey("attachments.id", ondelete="SET NULL"), nullable=True)

    company = relationship("Company")
