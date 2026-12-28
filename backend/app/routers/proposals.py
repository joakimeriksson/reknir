"""Proposals (förslag). An AI makes them, a person decides. See proposal_service."""

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user, verify_company_access
from app.models.company import Company
from app.models.proposal import Proposal, ProposalStatus
from app.models.user import User
from app.schemas.proposal import (
    ProposalApprove,
    ProposalCreate,
    ProposalDecision,
    ProposalDocument,
    ProposalList,
    ProposalListItem,
    ProposalResponse,
    ProposalUpdate,
)
from app.services import proposal_service
from app.services.proposal_service import ProposalError

router = APIRouter()


async def _get(db: Session, proposal_id: int, user: User) -> Proposal:
    proposal = db.query(Proposal).filter(Proposal.id == proposal_id).first()
    if proposal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Förslag {proposal_id} finns inte")
    await verify_company_access(proposal.company_id, user, db)
    return proposal


def _bad(error: ProposalError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))


def _name(user: User | None) -> str | None:
    return user.full_name if user else None


def _item(proposal: Proposal, preview: dict | None = None) -> dict:
    preview = preview or json.loads(proposal.preview)
    fields = ("id", "kind", "status", "title", "summary", "transaction_date", "created_at", "decision_note")
    return {
        **{name: getattr(proposal, name) for name in fields},
        "amount": float(proposal.amount),
        "has_document": bool(proposal.documents),
        "needs_document": proposal.kind in proposal_service.NEEDS_DOCUMENT,
        "created_by_name": _name(proposal.creator),
        "verifications": [step["number"] for step in preview["steps"] if step.get("number")],
    }


def _response(db: Session, proposal: Proposal, user: User) -> ProposalResponse:
    preview = proposal_service.current_preview(db, proposal, user)
    return ProposalResponse(
        **_item(proposal, preview),
        company_id=proposal.company_id,
        reason=proposal.reason,
        payload=json.loads(proposal.payload),
        original_payload=json.loads(proposal.original_payload) if proposal.original_payload else None,
        preview=preview,
        documents=[
            ProposalDocument(
                attachment_id=document.attachment_id,
                original_filename=document.attachment.original_filename,
                mime_type=document.attachment.mime_type,
                size_bytes=document.attachment.size_bytes,
                created_at=document.attachment.created_at,
            )
            for document in proposal.documents
        ],
        edited_by_name=_name(proposal.editor),
        edited_at=proposal.edited_at,
        decided_by_name=_name(proposal.decider),
        decided_at=proposal.decided_at,
    )


@router.post("/", response_model=ProposalResponse, status_code=status.HTTP_201_CREATED)
async def create_proposal(
    body: ProposalCreate,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Suggest a booking. Nothing is booked until a person approves it.

    400 with the reason if it could not be booked as it is. The same proposal again
    gives the one that is already waiting, with status 200.
    """
    await verify_company_access(body.company_id, current_user, db)
    company = db.query(Company).filter(Company.id == body.company_id).first()
    if company is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Företaget finns inte")
    try:
        proposal, is_new = proposal_service.create(
            db, company, body.kind, body.payload, body.reason, body.attachment_ids, current_user
        )
    except ProposalError as e:
        raise _bad(e) from e
    if not is_new:
        response.status_code = status.HTTP_200_OK
    return _response(db, proposal, current_user)


@router.get("/", response_model=ProposalList)
async def list_proposals(
    company_id: int = Query(...),
    status: Literal["pending", "approved", "rejected", "withdrawn"] | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Proposals of a company, the latest first, and how many there are of each status."""
    await verify_company_access(company_id, current_user, db)
    query = db.query(Proposal).filter(Proposal.company_id == company_id)
    if status:
        query = query.filter(Proposal.status == status)
    proposals = query.order_by(Proposal.id.desc()).limit(limit).offset(offset).all()
    return ProposalList(
        items=[ProposalListItem(**_item(proposal)) for proposal in proposals],
        counts=proposal_service.counts(db, company_id),
    )


@router.get("/{proposal_id}", response_model=ProposalResponse)
async def get_proposal(
    proposal_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_active_user)
):
    """A proposal and what approving it would do now, or did."""
    return _response(db, await _get(db, proposal_id, current_user), current_user)


@router.patch("/{proposal_id}", response_model=ProposalResponse)
async def update_proposal(
    proposal_id: int,
    body: ProposalUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Change a proposal before it is approved. Refused for API keys."""
    proposal = await _get(db, proposal_id, current_user)
    try:
        proposal_service.update(db, proposal, body.payload, body.attachment_ids, current_user)
    except ProposalError as e:
        raise _bad(e) from e
    return _response(db, proposal, current_user)


@router.post("/{proposal_id}/approve", response_model=ProposalResponse)
async def approve_proposal(
    proposal_id: int,
    body: ProposalApprove,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Book everything in the proposal, or nothing. Refused for API keys.

    409 if it has been decided already, or would no longer be booked as the person saw it.
    """
    await _get(db, proposal_id, current_user)
    try:
        proposal = proposal_service.approve(db, proposal_id, current_user, body.fingerprint)
    except ProposalError as e:
        raise _bad(e) from e
    return _response(db, proposal, current_user)


@router.post("/{proposal_id}/reject", response_model=ProposalResponse)
async def reject_proposal(
    proposal_id: int,
    body: ProposalDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Say no, with a reason that the AI can read. Refused for API keys."""
    proposal = await _get(db, proposal_id, current_user)
    proposal_service.close(db, proposal, ProposalStatus.REJECTED, current_user, body.note)
    return _response(db, proposal, current_user)


@router.post("/{proposal_id}/withdraw", response_model=ProposalResponse)
async def withdraw_proposal(
    proposal_id: int,
    body: ProposalDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Take back a proposal. Only the one who made it can."""
    proposal = await _get(db, proposal_id, current_user)
    if proposal.created_by != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Bara den som har lagt förslaget kan dra tillbaka det."
        )
    proposal_service.close(db, proposal, ProposalStatus.WITHDRAWN, current_user, body.note)
    return _response(db, proposal, current_user)
