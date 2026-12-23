"""Fixed asset register (anläggningsregister)."""

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user, verify_company_access
from app.models.fiscal_year import FiscalYear
from app.models.fixed_asset import FixedAsset
from app.models.user import User
from app.models.verification import Verification
from app.schemas.fixed_asset import (
    AssetCategoryResponse,
    FixedAssetCreate,
    FixedAssetDetail,
    FixedAssetDispose,
    FixedAssetRegister,
    FixedAssetResponse,
    FixedAssetTotals,
    FixedAssetUpdate,
    FixedAssetYear,
    PurchaseCandidate,
    ReconciliationRow,
)
from app.services import fixed_asset_service, tax_rates

router = APIRouter()

ZERO = Decimal("0")


def _fiscal_year(db: Session, company_id: int, fiscal_year_id: int) -> FiscalYear:
    fiscal_year = (
        db.query(FiscalYear).filter(FiscalYear.id == fiscal_year_id, FiscalYear.company_id == company_id).first()
    )
    if not fiscal_year:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Räkenskapsåret finns inte")
    return fiscal_year


async def _asset(db: Session, asset_id: int, current_user: User) -> FixedAsset:
    asset = db.query(FixedAsset).filter(FixedAsset.id == asset_id).first()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tillgången finns inte")
    await verify_company_access(asset.company_id, current_user, db)
    return asset


def _verification_label(db: Session, verification_id: int | None) -> str | None:
    if verification_id is None:
        return None
    v = db.query(Verification).filter(Verification.id == verification_id).first()
    return f"{v.series}{v.verification_number}" if v else None


def _response(db: Session, asset: FixedAsset, fiscal_year: FiscalYear | None = None) -> dict:
    category = fixed_asset_service.CATEGORIES.get(asset.category)
    data = {
        "id": asset.id,
        "company_id": asset.company_id,
        "name": asset.name,
        "description": asset.description,
        "category": asset.category,
        "category_label": category.label if category else asset.category,
        "asset_account": asset.asset_account,
        "accumulated_account": asset.accumulated_account,
        "expense_account": asset.expense_account,
        "acquisition_date": asset.acquisition_date,
        "acquisition_cost": asset.acquisition_cost,
        "residual_value": asset.residual_value,
        "useful_life_months": asset.useful_life_months,
        "opening_accumulated_depreciation": asset.opening_accumulated_depreciation,
        "opening_accumulated_as_of": asset.opening_accumulated_as_of,
        "purchase_verification_id": asset.purchase_verification_id,
        "purchase_verification_label": _verification_label(db, asset.purchase_verification_id),
        "disposed_date": asset.disposed_date,
        "disposal_amount": asset.disposal_amount,
        "disposal_verification_id": asset.disposal_verification_id,
        "has_booked_depreciation": fixed_asset_service.has_booked_depreciation(asset),
        "year": None,
    }
    if fiscal_year is not None:
        figures = fixed_asset_service.year_figures(asset, fiscal_year)
        data["year"] = FixedAssetYear(
            fiscal_year_id=fiscal_year.id, fiscal_year_label=fiscal_year.label, **figures.as_dict()
        )
    return data


def _detail(db: Session, asset: FixedAsset) -> FixedAssetDetail:
    return FixedAssetDetail(**_response(db, asset), plan=fixed_asset_service.plan(db, asset))


def _check_purchase_verification(db: Session, company_id: int, verification_id: int | None) -> None:
    if verification_id is None:
        return
    v = db.query(Verification).filter(Verification.id == verification_id).first()
    if v is None or v.company_id != company_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Inköpsverifikationen finns inte")


@router.get("/categories", response_model=list[AssetCategoryResponse])
async def list_categories(current_user: User = Depends(get_current_active_user)):
    return [c.as_dict() for c in fixed_asset_service.CATEGORIES.values()]


@router.get("/", response_model=FixedAssetRegister)
async def get_register(
    company_id: int = Query(...),
    fiscal_year_id: int = Query(...),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """The register for a fiscal year: every asset held during the year, the year's
    depreciation, and a reconciliation against the accounts."""
    await verify_company_access(company_id, current_user, db)
    fiscal_year = _fiscal_year(db, company_id, fiscal_year_id)
    rows = fixed_asset_service.register_for_year(db, company_id, fiscal_year)
    assets = [FixedAssetResponse(**_response(db, asset, fiscal_year)) for asset, _ in rows]

    totals = FixedAssetTotals(
        acquisition_cost=sum((Decimal(a.acquisition_cost) for a, f in rows if not f.disposed_in_year), ZERO),
        depreciation=sum((f.depreciation for _, f in rows), ZERO),
        accumulated_end=sum((f.accumulated_end for _, f in rows if not f.disposed_in_year), ZERO),
        book_value_end=sum((f.book_value_end for _, f in rows), ZERO),
    )
    pending = [f for a, f in rows if not f.booked and f.depreciation > 0]
    reconciliation = [ReconciliationRow(**r) for r in fixed_asset_service.reconcile(db, company_id, fiscal_year)]
    return FixedAssetRegister(
        fiscal_year_id=fiscal_year.id,
        fiscal_year_label=fiscal_year.label,
        fiscal_year_end=fiscal_year.end_date,
        assets=assets,
        totals=totals,
        depreciation_booked=not pending,
        reconciliation=reconciliation,
        reconciled=all(r.difference == 0 for r in reconciliation),
        half_price_base_amount=tax_rates.rates_for_fiscal_year_end(fiscal_year.end_date).half_price_base_amount,
        categories=[AssetCategoryResponse(**c.as_dict()) for c in fixed_asset_service.CATEGORIES.values()],
    )


@router.get("/purchase-candidates", response_model=list[PurchaseCandidate])
async def list_purchase_candidates(
    company_id: int = Query(...),
    fiscal_year_id: int = Query(...),
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Verifications that put something on an asset account and are not in the register yet."""
    await verify_company_access(company_id, current_user, db)
    fiscal_year = _fiscal_year(db, company_id, fiscal_year_id)
    return fixed_asset_service.purchase_candidates(db, company_id, fiscal_year)


@router.post("/", response_model=FixedAssetDetail, status_code=status.HTTP_201_CREATED)
async def create_asset(
    body: FixedAssetCreate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    await verify_company_access(body.company_id, current_user, db)
    _check_purchase_verification(db, body.company_id, body.purchase_verification_id)
    data = body.model_dump()
    overrides = {k: data.pop(k) for k in ("asset_account", "accumulated_account", "expense_account")}
    asset = FixedAsset(**{k: v for k, v in data.items() if k != "category"})
    try:
        fixed_asset_service.apply_category(asset, body.category)
        for key, value in overrides.items():
            if value is not None:
                setattr(asset, key, value)
        fixed_asset_service.validate(asset)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return _detail(db, asset)


@router.get("/{asset_id}", response_model=FixedAssetDetail)
async def get_asset(
    asset_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    return _detail(db, await _asset(db, asset_id, current_user))


@router.patch("/{asset_id}", response_model=FixedAssetDetail)
async def update_asset(
    asset_id: int,
    body: FixedAssetUpdate,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Change an asset. Once depreciation is booked only the name and description can
    change: the plan has been used in the accounts."""
    asset = await _asset(db, asset_id, current_user)
    update = body.model_dump(exclude_unset=True)
    if fixed_asset_service.has_booked_depreciation(asset) and any(
        k in fixed_asset_service.FINANCIAL_FIELDS for k in update
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Avskrivningar är redan bokförda, så bara benämning och beskrivning kan ändras. "
            "Är något annat fel: sälj eller utrangera tillgången och lägg upp den på nytt.",
        )
    if asset.disposed_date is not None and any(k in fixed_asset_service.FINANCIAL_FIELDS for k in update):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tillgången är redan avyttrad")
    if "purchase_verification_id" in update:
        _check_purchase_verification(db, asset.company_id, update["purchase_verification_id"])
    try:
        if "category" in update:
            fixed_asset_service.apply_category(asset, update.pop("category"))
        for key, value in update.items():
            if key in ("asset_account", "accumulated_account", "expense_account") and value is None:
                continue
            setattr(asset, key, value)
        fixed_asset_service.validate(asset)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    db.commit()
    db.refresh(asset)
    return _detail(db, asset)


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(
    asset_id: int, current_user: User = Depends(get_current_active_user), db: Session = Depends(get_db)
):
    """Remove an asset that was registered by mistake (nothing booked on it yet)."""
    asset = await _asset(db, asset_id, current_user)
    if fixed_asset_service.has_booked_depreciation(asset) or asset.disposed_date is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tillgången har bokförda avskrivningar och kan inte tas bort. Sälj eller utrangera den i stället.",
        )
    db.delete(asset)
    db.commit()


@router.post("/{asset_id}/dispose", response_model=FixedAssetDetail)
async def dispose_asset(
    asset_id: int,
    body: FixedAssetDispose,
    current_user: User = Depends(get_current_active_user),
    db: Session = Depends(get_db),
):
    """Sell or scrap the asset: books the depreciation up to the disposal, takes the
    asset out of the accounts and books the gain or loss."""
    asset = await _asset(db, asset_id, current_user)
    try:
        fixed_asset_service.dispose(
            db,
            asset,
            disposed_date=body.disposed_date,
            sale_amount=body.sale_amount,
            vat_amount=body.vat_amount,
            counter_account=body.counter_account,
        )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    db.commit()
    db.refresh(asset)
    return _detail(db, asset)
