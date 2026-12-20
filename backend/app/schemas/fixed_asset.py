from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.money import Amount


class FixedAssetCreate(BaseModel):
    company_id: int
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = None
    category: str = "inventarier"
    acquisition_date: date
    acquisition_cost: Decimal = Field(..., gt=0, description="Anskaffningsvärde exklusive moms")
    residual_value: Decimal = Field(Decimal("0"), ge=0)
    useful_life_months: int = Field(60, ge=1, le=600)
    opening_accumulated_depreciation: Decimal = Field(Decimal("0"), ge=0)
    opening_accumulated_as_of: date | None = None
    purchase_verification_id: int | None = None
    # Override the category's accounts (normally left out)
    asset_account: int | None = None
    accumulated_account: int | None = None
    expense_account: int | None = None


class FixedAssetUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    category: str | None = None
    acquisition_date: date | None = None
    acquisition_cost: Decimal | None = Field(None, gt=0)
    residual_value: Decimal | None = Field(None, ge=0)
    useful_life_months: int | None = Field(None, ge=1, le=600)
    opening_accumulated_depreciation: Decimal | None = Field(None, ge=0)
    opening_accumulated_as_of: date | None = None
    purchase_verification_id: int | None = None
    asset_account: int | None = None
    accumulated_account: int | None = None
    expense_account: int | None = None


class FixedAssetDispose(BaseModel):
    disposed_date: date
    sale_amount: Decimal = Field(Decimal("0"), ge=0, description="Försäljningspris exklusive moms; 0 vid utrangering")
    vat_amount: Decimal = Field(Decimal("0"), ge=0)
    counter_account: int = Field(1930, description="Där betalningen bokas, t.ex. 1930 eller 1510")


class FixedAssetYear(BaseModel):
    fiscal_year_id: int
    fiscal_year_label: str
    accumulated_start: Amount
    depreciation: Amount
    accumulated_end: Amount
    book_value_end: Amount
    booked: bool
    disposed_in_year: bool


class FixedAssetPlanRow(BaseModel):
    label: str
    start_date: date
    end_date: date
    fiscal_year_id: int | None = None
    depreciation: Amount
    accumulated: Amount
    book_value: Amount
    status: str  # booked | pending | plan


class FixedAssetResponse(BaseModel):
    id: int
    company_id: int
    name: str
    description: str | None = None
    category: str
    category_label: str
    asset_account: int
    accumulated_account: int
    expense_account: int
    acquisition_date: date
    acquisition_cost: Amount
    residual_value: Amount
    useful_life_months: int
    opening_accumulated_depreciation: Amount
    opening_accumulated_as_of: date | None = None
    purchase_verification_id: int | None = None
    purchase_verification_label: str | None = None
    disposed_date: date | None = None
    disposal_amount: Amount | None = None
    disposal_verification_id: int | None = None
    has_booked_depreciation: bool
    year: FixedAssetYear | None = None

    model_config = ConfigDict(from_attributes=True)


class FixedAssetDetail(FixedAssetResponse):
    plan: list[FixedAssetPlanRow]


class ReconciliationRow(BaseModel):
    account_number: int
    name: str
    kind: str  # asset | accumulated
    register: Amount
    ledger: Amount
    difference: Amount


class AssetCategoryResponse(BaseModel):
    key: str
    label: str
    asset_account: int
    accumulated_account: int
    expense_account: int


class FixedAssetTotals(BaseModel):
    acquisition_cost: Amount
    depreciation: Amount
    accumulated_end: Amount
    book_value_end: Amount


class FixedAssetRegister(BaseModel):
    fiscal_year_id: int
    fiscal_year_label: str
    fiscal_year_end: date
    assets: list[FixedAssetResponse]
    totals: FixedAssetTotals
    depreciation_booked: bool
    reconciliation: list[ReconciliationRow]
    reconciled: bool
    half_price_base_amount: int
    categories: list[AssetCategoryResponse]


class PurchaseCandidate(BaseModel):
    verification_id: int
    label: str
    transaction_date: date
    description: str
    account_number: int
    amount: Amount
    category: str
    accumulated_account: int
