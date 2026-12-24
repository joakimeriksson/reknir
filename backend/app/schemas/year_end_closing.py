"""Request bodies for the year-end closing. Responses are the service's dicts."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class ClosingUpdate(BaseModel):
    current_step: int | None = Field(None, ge=1, le=5)
    pfond_choice: Literal["max", "none", "custom"] | None = None
    pfond_amount: Decimal | None = Field(None, ge=0)
    voluntary_reversals: list[int] | None = None
    non_deductible_extra: Decimal | None = Field(None, ge=0)
    tax_free_extra: Decimal | None = Field(None, ge=0)
    excluded_tax_accounts: list[int] | None = None
    pension_base_override: Decimal | None = Field(None, ge=0)
    previous_loss_override: Decimal | None = Field(None, ge=0)
    ne_fund_reversal: Decimal | None = Field(None, ge=0)
    ne_previous_self_employment_deduction: Decimal | None = Field(None, ge=0)
    ne_assessed_contributions: Decimal | None = Field(None, ge=0)
    ne_contribution_category: Literal["full", "pension_only", "none", "passive"] | None = None
    ne_simplified_accounts: bool | None = None


class AdjustmentCreate(BaseModel):
    kind: str
    description: str = Field(..., min_length=1, max_length=255)
    debit_account: int
    credit_account: int
    amount: Decimal = Field(..., ge=0)
    reverse_next_year: bool | None = None


class AdjustmentUpdate(BaseModel):
    description: str | None = Field(None, min_length=1, max_length=255)
    debit_account: int | None = None
    credit_account: int | None = None
    amount: Decimal | None = Field(None, ge=0)
    reverse_next_year: bool | None = None


class ReconciliationUpdate(BaseModel):
    statement_balance: Decimal | None = None
    note: str | None = None


class ChecklistUpdate(BaseModel):
    status: Literal["open", "done", "not_applicable"]
    note: str | None = None


class AcknowledgementCreate(BaseModel):
    code: str = Field(..., min_length=1, max_length=60)
    note: str = Field(..., min_length=1, max_length=1000)


class CashCutoffCreate(BaseModel):
    # the last VAT period is already declared; the user will correct that declaration
    after_declaration: bool = False


class CompleteRequest(BaseModel):
    confirm: bool = False


class ReopenRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=2000)


class AppropriationRequest(BaseModel):
    meeting_date: date
    dividend: Decimal = Field(Decimal("0"), ge=0)


class FiledRequest(BaseModel):
    kind: Literal["declaration", "annual_report"]
    filed_on: date | None = None


class MarkClosedRequest(BaseModel):
    note: str | None = Field(None, max_length=1000)
