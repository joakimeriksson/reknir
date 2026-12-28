"""Year-end closing (bokslut) as a sub-resource of the fiscal year."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user, require_admin, verify_company_access
from app.models.company import Company
from app.models.fiscal_year import FiscalYear
from app.models.user import User
from app.models.year_end_closing import YearEndAdjustment, YearEndClosing
from app.schemas.year_end_closing import (
    AcknowledgementCreate,
    AdjustmentCreate,
    AdjustmentUpdate,
    AppropriationRequest,
    CashCutoffCreate,
    ChecklistUpdate,
    ClosingUpdate,
    CompleteRequest,
    FiledRequest,
    MarkClosedRequest,
    ReconciliationUpdate,
    ReopenRequest,
)
from app.services import (
    declaration_service,
    fiscal_year_service,
    ledger_service,
    sru_service,
)
from app.services import year_end_closing_service as service
from app.services.ledger_service import PeriodLockedError

router = APIRouter()


@contextmanager
def _errors(db: Session) -> Iterator[None]:
    try:
        yield
    except PeriodLockedError as e:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e)) from e
    except (service.ClosingError, sru_service.SruError, ValueError) as e:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e


async def _context(db: Session, fiscal_year_id: int, user: User) -> tuple[FiscalYear, Company]:
    fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).first()
    if fiscal_year is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Räkenskapsåret finns inte")
    await verify_company_access(fiscal_year.company_id, user, db)
    company = db.query(Company).filter(Company.id == fiscal_year.company_id).first()
    return fiscal_year, company


def _closing(db: Session, fiscal_year: FiscalYear) -> YearEndClosing:
    closing = service.get_closing(db, fiscal_year)
    if closing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bokslutet är inte påbörjat")
    return closing


# ---------------------------------------------------------------------------
# overview and progress
# ---------------------------------------------------------------------------


@router.get("/year-end/closings")
async def list_closings(
    company_id: int = Query(...),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """The closing status of every fiscal year (for the fiscal year list)."""
    await verify_company_access(company_id, current_user, db)
    years = db.query(FiscalYear).filter(FiscalYear.company_id == company_id).all()
    closings = {c.fiscal_year_id: c for c in db.query(YearEndClosing).filter(YearEndClosing.company_id == company_id)}
    return [
        {
            "fiscal_year_id": fy.id,
            "status": service.status_of(fy, closings.get(fy.id)),
            "current_step": closings[fy.id].current_step if fy.id in closings else 0,
            "completed_at": closings[fy.id].completed_at if fy.id in closings else None,
            "declaration_filed_on": closings[fy.id].declaration_filed_on if fy.id in closings else None,
            "annual_report_filed_on": closings[fy.id].annual_report_filed_on if fy.id in closings else None,
        }
        for fy in years
    ]


@router.get("/fiscal-years/{fiscal_year_id}/closing")
async def get_closing(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    return service.overview(db, company, fiscal_year, current_user)


@router.post("/fiscal-years/{fiscal_year_id}/closing/start")
async def start_closing(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    with _errors(db):
        service.get_or_start(db, fiscal_year, current_user)
        db.commit()
    return service.overview(db, company, fiscal_year, current_user)


@router.patch("/fiscal-years/{fiscal_year_id}/closing")
async def update_closing(
    fiscal_year_id: int,
    body: ClosingUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Save the user's answers: the step reached and the tax choices."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    update = body.model_dump(exclude_unset=True)
    with _errors(db):
        if set(update) - {"current_step"}:
            service.assert_editable(closing)
        if update.get("pfond_choice") == "custom" and update.get("pfond_amount", closing.pfond_amount) is None:
            raise service.ClosingError("Ange beloppet för periodiseringsfonden")
        for key, value in update.items():
            if key == "voluntary_reversals":
                service.check_reversal_order(db, fiscal_year, value or [])
                closing.set_list(key, value or [])
            elif key == "excluded_tax_accounts":
                closing.set_list(key, value or [])
            elif key == "current_step":
                if closing.status == "in_progress":
                    closing.current_step = value
            else:
                setattr(closing, key, value)
        db.commit()
    return service.overview(db, company, fiscal_year, current_user)


# ---------------------------------------------------------------------------
# step 1: checks, reconciliation, checklist
# ---------------------------------------------------------------------------


@router.get("/fiscal-years/{fiscal_year_id}/closing/checks")
async def get_checks(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = service.get_closing(db, fiscal_year)
    checks = service.run_checks(db, company, fiscal_year, closing)
    balances = fiscal_year_service.closing_balances(db, fiscal_year)
    through = ledger_service.locked_through(db, company.id)
    return {
        "checks": [c.as_dict() for c in checks],
        "counts": service.check_counts(checks),
        "reconciliations": service.reconciliation_rows(db, fiscal_year, closing, balances),
        "checklist": service.checklist(fiscal_year, closing),
        "cash_cutoff": service.cutoff_candidates(db, company, fiscal_year),
        "cash_cutoff_locked": bool(through and through >= fiscal_year.end_date),
    }


@router.put("/fiscal-years/{fiscal_year_id}/closing/reconciliations/{account_number}")
async def put_reconciliation(
    fiscal_year_id: int,
    account_number: int,
    body: ReconciliationUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    fiscal_year, _ = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        service.set_reconciliation(db, closing, account_number, body.statement_balance, body.note, current_user)
        db.commit()
    return {"ok": True}


@router.put("/fiscal-years/{fiscal_year_id}/closing/checklist/{key}")
async def put_checklist_item(
    fiscal_year_id: int,
    key: str,
    body: ChecklistUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    fiscal_year, _ = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        service.set_checklist_item(db, closing, key, body.status, body.note, current_user)
        db.commit()
    return service.checklist(fiscal_year, closing)


@router.post("/fiscal-years/{fiscal_year_id}/closing/acknowledgements")
async def add_acknowledgement(
    fiscal_year_id: int,
    body: AcknowledgementCreate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Acknowledge a warning with an explanation (kvittera)."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        checks = service.run_checks(db, company, fiscal_year, closing)
        detail = next((c.detail for c in checks if c.code == body.code), None)
        service.acknowledge(closing, body.code, body.note, current_user, detail)
        db.commit()
    return closing.get_list("acknowledgements")


@router.delete("/fiscal-years/{fiscal_year_id}/closing/acknowledgements/{code}")
async def delete_acknowledgement(
    fiscal_year_id: int,
    code: str,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    fiscal_year, _ = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        service.remove_acknowledgement(closing, code)
        db.commit()
    return closing.get_list("acknowledgements")


@router.get("/fiscal-years/{fiscal_year_id}/closing/cash-method-cutoff")
async def get_cash_cutoff(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = service.get_closing(db, fiscal_year)
    booked = []
    if closing is not None:
        from app.models.verification import Verification

        for vid in closing.get_list("cutoff_verification_ids"):
            v = db.get(Verification, vid)
            if v is not None:
                booked.append(service._verification_view(v))
    return {"candidates": service.cutoff_candidates(db, company, fiscal_year), "booked": booked}


@router.post("/fiscal-years/{fiscal_year_id}/closing/cash-method-cutoff")
async def book_cash_cutoff(
    fiscal_year_id: int,
    body: CashCutoffCreate | None = None,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Cash method: book the invoices that were unpaid at the end of the year."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        booked = service.book_cutoff(
            db, company, fiscal_year, closing, current_user, bool(body and body.after_declaration)
        )
        db.commit()
    return {"booked": [service._verification_view(v) for v in booked]}


# ---------------------------------------------------------------------------
# step 2: adjustments
# ---------------------------------------------------------------------------


@router.get("/fiscal-years/{fiscal_year_id}/closing/adjustments")
async def get_adjustments(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    return service.adjustments_view(db, company, fiscal_year, closing)


@router.post("/fiscal-years/{fiscal_year_id}/closing/adjustments", status_code=status.HTTP_201_CREATED)
async def create_adjustment(
    fiscal_year_id: int,
    body: AdjustmentCreate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        service.assert_editable(closing)
        kind = service.ADJUSTMENT_KINDS.get(body.kind)
        if kind is None:
            raise service.ClosingError(f"Okänd typ av justering: {body.kind}")
        adj = YearEndAdjustment(
            closing_id=closing.id,
            kind=body.kind,
            description=body.description.strip(),
            debit_account=body.debit_account,
            credit_account=body.credit_account,
            amount=body.amount,
            reverse_next_year=kind.reverse_next_year if body.reverse_next_year is None else body.reverse_next_year,
            sort_order=len(closing.adjustments),
            created_by=service.user_label(current_user),
        )
        service.validate_adjustment(adj)
        db.add(adj)
        closing.adjustments.append(adj)
        db.commit()
    return service.adjustments_view(db, company, fiscal_year, closing)


@router.patch("/fiscal-years/{fiscal_year_id}/closing/adjustments/{adjustment_id}")
async def update_adjustment(
    fiscal_year_id: int,
    adjustment_id: int,
    body: AdjustmentUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    adj = next((a for a in closing.adjustments if a.id == adjustment_id), None)
    if adj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Justeringen finns inte")
    with _errors(db):
        service.assert_editable(closing)
        for key, value in body.model_dump(exclude_unset=True).items():
            if value is not None:
                setattr(adj, key, value.strip() if isinstance(value, str) else value)
        service.validate_adjustment(adj)
        db.commit()
    return service.adjustments_view(db, company, fiscal_year, closing)


@router.delete("/fiscal-years/{fiscal_year_id}/closing/adjustments/{adjustment_id}")
async def delete_adjustment(
    fiscal_year_id: int,
    adjustment_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    adj = next((a for a in closing.adjustments if a.id == adjustment_id), None)
    if adj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Justeringen finns inte")
    with _errors(db):
        service.assert_editable(closing)
        closing.adjustments.remove(adj)
        db.delete(adj)
        db.commit()
    return service.adjustments_view(db, company, fiscal_year, closing)


# ---------------------------------------------------------------------------
# steps 3-5: tax, plan, complete
# ---------------------------------------------------------------------------


@router.get("/fiscal-years/{fiscal_year_id}/closing/tax")
async def get_tax(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        return service.tax_view(db, company, fiscal_year, closing)


@router.get("/fiscal-years/{fiscal_year_id}/closing/plan")
async def get_plan(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        return service.plan_view(db, company, fiscal_year, closing)


@router.get("/fiscal-years/{fiscal_year_id}/closing/summary")
async def get_summary(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        return service.summary_for_completion(db, company, fiscal_year, closing)


@router.post("/fiscal-years/{fiscal_year_id}/closing/complete")
async def complete_closing(
    fiscal_year_id: int,
    body: CompleteRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Book the closing, close the year and open the next one. All or nothing."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    if not body.confirm:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bekräfta att bokslutet ska slutföras")
    with _errors(db):
        result = service.complete(db, company, fiscal_year, closing, current_user)
        db.commit()
    return {**result, "overview": service.overview(db, company, fiscal_year, current_user)}


@router.post("/fiscal-years/{fiscal_year_id}/closing/reopen")
async def reopen_closing(
    fiscal_year_id: int,
    body: ReopenRequest,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Admin: open a closed year again. The closing entries are reversed in both years."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    with _errors(db):
        closing = service.get_for_reopen(db, fiscal_year)
        if closing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bokslutet är inte påbörjat")
        result = service.reopen(db, company, fiscal_year, closing, current_user, body.reason)
        db.commit()
    return {**result, "overview": service.overview(db, company, fiscal_year, current_user)}


@router.post("/fiscal-years/{fiscal_year_id}/closing/appropriation")
async def book_appropriation(
    fiscal_year_id: int,
    body: AppropriationRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """The årsstämma's decision on the result (vinstdisposition), for an aktiebolag."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        verification = service.book_appropriation(
            db, company, fiscal_year, closing, current_user, body.meeting_date, body.dividend
        )
        db.commit()
        db.refresh(verification)
    return {
        "verification": service._verification_view(verification),
        "overview": service.overview(db, company, fiscal_year, current_user),
    }


@router.put("/fiscal-years/{fiscal_year_id}/closing/filed")
async def set_filed(
    fiscal_year_id: int,
    body: FiledRequest,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Mark the tax return or the annual report as filed (or not). Once filed, the
    year can no longer be reopened."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    if body.filed_on is None and not current_user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bara en administratör kan ångra inlämnad")
    with _errors(db):
        service.set_filed(db, company, closing, body.kind, body.filed_on, current_user)
        db.commit()
    return service.overview(db, company, fiscal_year, current_user)


@router.post("/fiscal-years/{fiscal_year_id}/mark-closed")
async def mark_closed(
    fiscal_year_id: int,
    body: MarkClosedRequest | None = None,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Mark a year as closed when its bokslut was made in another program."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    with _errors(db):
        service.mark_closed_elsewhere(db, fiscal_year, current_user, body.note if body else None)
        db.commit()
    return service.overview(db, company, fiscal_year, current_user)


# ---------------------------------------------------------------------------
# tax return
# ---------------------------------------------------------------------------


@router.get("/fiscal-years/{fiscal_year_id}/closing/declaration")
async def get_declaration(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    with _errors(db):
        decl = declaration_service.declaration(db, company, fiscal_year, closing)
    decl.pop("raw", None)
    return decl


@router.get("/fiscal-years/{fiscal_year_id}/closing/declaration/sru/{which}")
async def download_sru(
    fiscal_year_id: int,
    which: str,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """INFO.SRU or BLANKETTER.SRU for Skatteverket's Filöverföring (only once the closing is completed)."""
    fiscal_year, company = await _context(db, fiscal_year_id, current_user)
    closing = _closing(db, fiscal_year)
    if closing.status != "completed":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Slutför bokslutet först")
    with _errors(db):
        if which == "info":
            content, filename = sru_service.info_sru(company), "INFO.SRU"
        elif which == "blanketter":
            decl = declaration_service.declaration(db, company, fiscal_year, closing)
            content = sru_service.blanketter_sru(
                company,
                declaration_service.sru_blocks(decl),
                declaration_service.period_code(fiscal_year.end_date),
                fiscal_year.start_date,
                fiscal_year.end_date,
            )
            filename = "BLANKETTER.SRU"
        else:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Okänd fil")
    return Response(
        content=content,
        media_type="text/plain; charset=iso-8859-1",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
