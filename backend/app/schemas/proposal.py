"""What a proposal may contain. Accounts are given by number, since ids differ between fiscal years."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models.company import PaymentType

Amount = Decimal


class _Strict(BaseModel):
    # A misspelt field would otherwise be dropped, and the booking be another than intended
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _account(**kwargs):
    return Field(..., ge=1000, le=9999, **kwargs)


class PostingRow(_Strict):
    account_number: int = _account()
    debit: Amount = Field(Decimal("0"), ge=0)
    credit: Amount = Field(Decimal("0"), ge=0)
    description: str | None = Field(None, max_length=300)

    @model_validator(mode="after")
    def one_side(self):
        if bool(self.debit) == bool(self.credit):
            raise ValueError(f"Raden på konto {self.account_number} ska ha ett belopp i antingen debet eller kredit")
        return self


class VerificationPayload(_Strict):
    series: str = Field("A", min_length=1, max_length=10)
    transaction_date: date
    description: str = Field(..., min_length=3, max_length=300)
    lines: list[PostingRow] = Field(..., min_length=2, max_length=200)

    @model_validator(mode="after")
    def balanced(self):
        debit = sum((row.debit for row in self.lines), Decimal("0"))
        credit = sum((row.credit for row in self.lines), Decimal("0"))
        if debit != credit:
            raise ValueError(f"Verifikationen är inte i balans: debet {debit}, kredit {credit}")
        return self


class NewContact(_Strict):
    name: str = Field(..., min_length=1, max_length=200)
    org_number: str | None = Field(None, max_length=15)
    contact_person: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    address: str | None = None
    postal_code: str | None = Field(None, max_length=10)
    city: str | None = None
    country: str = "Sverige"
    payment_terms_days: int = Field(30, ge=0, le=365)

    @field_validator("*", mode="before")
    @classmethod
    def empty_is_missing(cls, value):
        return None if isinstance(value, str) and not value.strip() else value


class NewSupplier(NewContact):
    payment_type: PaymentType | None = None
    bankgiro_number: str | None = None
    plusgiro_number: str | None = None
    clearing_number: str | None = None
    account_number: str | None = None
    iban: str | None = None
    bic: str | None = None


class InvoiceRow(_Strict):
    description: str = Field(..., min_length=1, max_length=500)
    quantity: Decimal = Field(Decimal("1"), gt=0)
    unit_price: Decimal = Field(..., ge=0)
    vat_rate: Decimal = Field(..., ge=0, le=100)
    account_number: int | None = Field(None, ge=1000, le=9999)


class CustomerInvoiceRow(InvoiceRow):
    unit: str = "st"


class InvoicePaid(_Strict):
    """The invoice is already paid, in full."""

    payment_date: date
    account_number: int = Field(1930, ge=1000, le=9999)


def _check_due_date(invoice) -> None:
    if invoice.due_date < invoice.invoice_date:
        raise ValueError("Förfallodatum kan inte vara före fakturadatum")


class SupplierInvoicePayload(_Strict):
    supplier_id: int | None = None
    new_supplier: NewSupplier | None = None
    supplier_invoice_number: str = Field(..., min_length=1, max_length=100)
    invoice_date: date
    due_date: date
    ocr_number: str | None = None
    reference: str | None = None
    vat_type: Literal["domestic", "eu_goods", "eu_services"] = "domestic"
    lines: list[InvoiceRow] = Field(..., min_length=1, max_length=200)
    # What it says on the invoice, to catch a line that an AI has misread
    total_amount: Amount | None = Field(None, ge=0)
    payment: InvoicePaid | None = None
    allow_duplicate: bool = False

    @model_validator(mode="after")
    def one_supplier(self):
        if (self.supplier_id is None) == (self.new_supplier is None):
            raise ValueError("Ange antingen en befintlig eller en ny leverantör")
        _check_due_date(self)
        return self


class CustomerInvoicePayload(_Strict):
    customer_id: int | None = None
    new_customer: NewContact | None = None
    invoice_date: date
    due_date: date
    reference: str | None = None
    our_reference: str | None = None
    message: str | None = None
    lines: list[CustomerInvoiceRow] = Field(..., min_length=1, max_length=200)

    @model_validator(mode="after")
    def one_customer(self):
        if (self.customer_id is None) == (self.new_customer is None):
            raise ValueError("Ange antingen en befintlig eller en ny kund")
        _check_due_date(self)
        return self


class PaymentPayload(_Strict):
    invoice_kind: Literal["customer", "supplier"]
    invoice_id: int
    payment_date: date
    amount: Amount | None = Field(None, gt=0)  # the whole rest if left out
    account_number: int = Field(1930, ge=1000, le=9999)
    reference: str | None = None


class ExpensePayload(_Strict):
    employee_name: str = Field(..., min_length=1, max_length=200)
    expense_date: date
    description: str = Field(..., min_length=3, max_length=300)
    amount: Amount = Field(..., gt=0)  # including VAT
    vat_amount: Amount = Field(Decimal("0"), ge=0)
    expense_account_number: int = _account()
    payable_account_number: int = _account()

    @model_validator(mode="after")
    def vat_is_part_of_the_amount(self):
        if self.vat_amount > self.amount * Decimal("0.2") + Decimal("0.01"):
            raise ValueError("Momsen kan inte vara mer än 20 % av beloppet inklusive moms")
        return self


class ReversalPayload(_Strict):
    verification_id: int
    transaction_date: date | None = None  # today if left out
    description: str | None = Field(None, max_length=300)
    replacement: VerificationPayload | None = None  # booked as it should have been


PAYLOADS: dict[str, type[BaseModel]] = {
    "verification": VerificationPayload,
    "supplier_invoice": SupplierInvoicePayload,
    "customer_invoice": CustomerInvoicePayload,
    "payment": PaymentPayload,
    "expense": ExpensePayload,
    "reversal": ReversalPayload,
}


class ProposalCreate(_Strict):
    company_id: int
    kind: Literal["verification", "supplier_invoice", "customer_invoice", "payment", "expense", "reversal"]
    payload: dict[str, Any]
    reason: str = Field(..., min_length=10, max_length=2000)
    attachment_ids: list[int] = Field(default_factory=list, max_length=20)


class ProposalUpdate(_Strict):
    payload: dict[str, Any] | None = None
    attachment_ids: list[int] | None = Field(None, max_length=20)


class ProposalApprove(_Strict):
    fingerprint: str  # of the preview the person saw


class ProposalDecision(_Strict):
    note: str | None = Field(None, max_length=1000)


class ProposalDocument(BaseModel):
    attachment_id: int
    original_filename: str
    mime_type: str
    size_bytes: int
    created_at: datetime


class BookedVerification(BaseModel):
    number: str
    fiscal_year: str | None = None


class ProposalListItem(BaseModel):
    id: int
    kind: str
    status: str
    title: str
    summary: str
    transaction_date: date
    amount: float
    has_document: bool
    needs_document: bool
    created_at: datetime
    created_by_name: str | None = None
    decision_note: str | None = None
    verifications: list[BookedVerification] = []


class ProposalList(BaseModel):
    items: list[ProposalListItem]
    counts: dict[str, int]


class ProposalResponse(ProposalListItem):
    company_id: int
    reason: str
    payload: dict[str, Any]
    original_payload: dict[str, Any] | None = None
    preview: dict[str, Any]
    documents: list[ProposalDocument]
    edited_by_name: str | None = None
    edited_at: datetime | None = None
    decided_by_name: str | None = None
    decided_at: datetime | None = None


class UploadLinkCreate(BaseModel):
    company_id: int


class UploadLinkResponse(BaseModel):
    token: str
    expires_at: datetime


class UploadLinkInfo(BaseModel):
    company_name: str
    expires_at: datetime


class UploadedFile(BaseModel):
    attachment_id: int
    original_filename: str
