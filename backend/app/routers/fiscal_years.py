from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user, get_user_company_ids, verify_company_access
from app.models.account import Account
from app.models.attachment import AttachmentLink, EntityType
from app.models.company import Company
from app.models.fiscal_year import FiscalYear
from app.models.user import User
from app.models.verification import Verification
from app.models.year_end_closing import ClosingStatus, YearEndClosing
from app.schemas.fiscal_year import FiscalYearCreate, FiscalYearResponse, FiscalYearUpdate
from app.services import fiscal_year_service

router = APIRouter()


@router.post("/", response_model=FiscalYearResponse, status_code=status.HTTP_201_CREATED)
def create_fiscal_year(
    fiscal_year: FiscalYearCreate, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    """Create a new fiscal year"""
    # Verify user has access to this company
    company_ids = get_user_company_ids(current_user, db)
    if fiscal_year.company_id not in company_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=f"You don't have access to company {fiscal_year.company_id}"
        )

    # Verify company exists
    company = db.query(Company).filter(Company.id == fiscal_year.company_id).first()
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Company {fiscal_year.company_id} not found")

    # Check for overlapping fiscal years
    overlapping = (
        db.query(FiscalYear)
        .filter(
            FiscalYear.company_id == fiscal_year.company_id,
            FiscalYear.start_date <= fiscal_year.end_date,
            FiscalYear.end_date >= fiscal_year.start_date,
        )
        .first()
    )

    if overlapping:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Fiscal year overlaps with existing fiscal year {overlapping.label}",
        )

    # Create fiscal year
    db_fiscal_year = FiscalYear(**fiscal_year.model_dump())
    db.add(db_fiscal_year)
    db.commit()
    db.refresh(db_fiscal_year)

    return db_fiscal_year


@router.get("/", response_model=list[FiscalYearResponse])
def list_fiscal_years(
    company_id: int = Query(..., description="Company ID"),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
    _: None = Depends(verify_company_access),
):
    """List all fiscal years for a company"""
    fiscal_years = (
        db.query(FiscalYear).filter(FiscalYear.company_id == company_id).order_by(FiscalYear.year.desc()).all()
    )
    counts = dict(
        db.query(Account.fiscal_year_id, func.count(Account.id))
        .filter(Account.company_id == company_id)
        .group_by(Account.fiscal_year_id)
        .all()
    )
    for fiscal_year in fiscal_years:
        fiscal_year.account_count = counts.get(fiscal_year.id, 0)

    return fiscal_years


@router.get("/{fiscal_year_id}", response_model=FiscalYearResponse)
def get_fiscal_year(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    """Get a specific fiscal year"""
    fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).first()
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Fiscal year {fiscal_year_id} not found")

    # Verify access
    company_ids = get_user_company_ids(current_user, db)
    if fiscal_year.company_id not in company_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this fiscal year")

    return fiscal_year


@router.get("/current/by-company/{company_id}", response_model=FiscalYearResponse | None)
def get_current_fiscal_year(
    company_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    """Get the current fiscal year for a company (based on today's date)"""
    # Verify access
    company_ids = get_user_company_ids(current_user, db)
    if company_id not in company_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this company")

    today = date.today()

    fiscal_year = (
        db.query(FiscalYear)
        .filter(FiscalYear.company_id == company_id, FiscalYear.start_date <= today, FiscalYear.end_date >= today)
        .first()
    )

    return fiscal_year


@router.patch("/{fiscal_year_id}", response_model=FiscalYearResponse)
def update_fiscal_year(
    fiscal_year_id: int,
    fiscal_year_update: FiscalYearUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Update a fiscal year"""
    fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).first()
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Fiscal year {fiscal_year_id} not found")

    # Verify access
    company_ids = get_user_company_ids(current_user, db)
    if fiscal_year.company_id not in company_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this fiscal year")

    # Update fields
    update_data = fiscal_year_update.model_dump(exclude_unset=True)
    if "is_closed" in update_data and update_data["is_closed"] != fiscal_year.is_closed:
        closing = db.query(YearEndClosing).filter(YearEndClosing.fiscal_year_id == fiscal_year.id).first()
        if closing is not None and closing.status == ClosingStatus.COMPLETED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Året är stängt genom bokslutet. Använd Öppna igen i bokslutet, så rättas bokslutets poster.",
            )
        # once the year-end closing manages the year, the flag changes through it so the two stay in step
        # a year closed before the year-end closing existed has no closing on record
        if fiscal_year.is_closed and (closing is None or closing.status == ClosingStatus.CLOSED_ELSEWHERE):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Året är stängt. En administratör öppnar det igen under Bokslut.",
            )
        if closing is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Bokslutet för året är påbörjat. Slutför det, eller markera året som stängt under Bokslut.",
            )
    for field, value in update_data.items():
        setattr(fiscal_year, field, value)

    db.commit()
    db.refresh(fiscal_year)
    return fiscal_year


@router.delete("/{fiscal_year_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_fiscal_year(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    """Delete a fiscal year and its chart of accounts. A year with verifications or documents is kept."""
    # Locked, so that no document is saved on the year while it is deleted
    fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).with_for_update().first()
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Fiscal year {fiscal_year_id} not found")

    # Verify access
    company_ids = get_user_company_ids(current_user, db)
    if fiscal_year.company_id not in company_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this fiscal year")

    closing = db.query(YearEndClosing).filter(YearEndClosing.fiscal_year_id == fiscal_year.id).first()
    if closing is not None and closing.status == ClosingStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"{fiscal_year.label} är stängt genom bokslutet och kan inte tas bort. "
                "Öppna det igen under Bokslut först."
            ),
        )

    # Before the documents: nobody should take those off a year that cannot be deleted anyway
    if db.query(Verification.id).filter(Verification.fiscal_year_id == fiscal_year_id).first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{fiscal_year.label} har verifikationer och kan inte tas bort.",
        )

    documents = (
        db.query(AttachmentLink)
        .filter(AttachmentLink.entity_type == EntityType.FISCAL_YEAR, AttachmentLink.entity_id == fiscal_year_id)
        .count()
    )
    if documents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{fiscal_year.label} har {documents} sparade dokument. Ta bort dem under Bokslut först.",
        )

    label = fiscal_year.label
    try:
        db.query(Account).filter(Account.fiscal_year_id == fiscal_year_id).delete(synchronize_session=False)
        db.delete(fiscal_year)
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{label} kan inte tas bort, för årets konton används av fakturor, utlägg eller standardkonton.",
        ) from e
    return None


@router.post("/{fiscal_year_id}/assign-verifications", status_code=status.HTTP_200_OK)
def assign_verifications_to_fiscal_year(
    fiscal_year_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    """
    Assign all unassigned verifications to this fiscal year based on transaction_date.
    Also reassign verifications that fall within this fiscal year's date range.
    """
    fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).first()
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Fiscal year {fiscal_year_id} not found")

    # Verify access
    company_ids = get_user_company_ids(current_user, db)
    if fiscal_year.company_id not in company_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this fiscal year")

    # Find verifications within this fiscal year's date range
    verifications = (
        db.query(Verification)
        .filter(
            Verification.company_id == fiscal_year.company_id,
            Verification.transaction_date >= fiscal_year.start_date,
            Verification.transaction_date <= fiscal_year.end_date,
        )
        .all()
    )

    count = 0
    for verification in verifications:
        verification.fiscal_year_id = fiscal_year_id
        count += 1

    db.commit()

    return {
        "message": f"Assigned {count} verifications to fiscal year {fiscal_year.label}",
        "verifications_assigned": count,
    }


def _get_accessible_fiscal_year(db: Session, fiscal_year_id: int, current_user: User) -> FiscalYear:
    fiscal_year = db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id).first()
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Fiscal year {fiscal_year_id} not found")
    if fiscal_year.company_id not in get_user_company_ids(current_user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You don't have access to this fiscal year")
    return fiscal_year


@router.post("/{fiscal_year_id}/copy-chart-of-accounts", status_code=status.HTTP_200_OK)
def copy_chart_of_accounts(
    fiscal_year_id: int,
    source_fiscal_year_id: int | None = None,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """
    Copy chart of accounts from a previous fiscal year to this fiscal year.
    If source_fiscal_year_id is not provided, uses the most recent previous fiscal year.
    Balance-sheet accounts get the previous year's closing balance as opening balance.
    """
    target = _get_accessible_fiscal_year(db, fiscal_year_id, current_user)
    source = None
    if source_fiscal_year_id:
        source = db.query(FiscalYear).filter(FiscalYear.id == source_fiscal_year_id).first()
        if not source:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"Source fiscal year {source_fiscal_year_id} not found"
            )
    try:
        result = fiscal_year_service.copy_chart_of_accounts(db, target, source)
    except LookupError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    db.commit()
    return result


@router.get("/{fiscal_year_id}/opening-balance-check")
def check_opening_balances(
    fiscal_year_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Accounts whose opening balance (IB) differs from the previous year's closing balance (UB)."""
    fiscal_year = _get_accessible_fiscal_year(db, fiscal_year_id, current_user)
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    if previous is None:
        return {"previous_fiscal_year_id": None, "differences": []}
    differences = fiscal_year_service.opening_balance_differences(db, previous, fiscal_year)
    return {
        "previous_fiscal_year_id": previous.id,
        "previous_fiscal_year_label": previous.label,
        "differences": [
            {**d, **{k: float(d[k]) for k in ("opening_balance", "expected", "difference")}} for d in differences
        ],
    }


@router.post("/{fiscal_year_id}/carry-opening-balances")
def carry_opening_balances(
    fiscal_year_id: int,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Set this year's opening balances from the previous year's closing balances."""
    fiscal_year = _get_accessible_fiscal_year(db, fiscal_year_id, current_user)
    if fiscal_year.is_closed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"Räkenskapsåret {fiscal_year.label} är stängt"
        )
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    if previous is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Det finns inget tidigare räkenskapsår")
    problem = fiscal_year_service.carry_problem(db, previous)
    if problem:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)
    result = fiscal_year_service.carry_opening_balances(db, previous, fiscal_year)
    db.commit()
    return result
