"""Year-end closing (bokslut): one record per fiscal year, with what the user has
entered along the way. Nothing is booked until the closing is completed; the
postings are computed from the ledger and these answers every time they are
shown, so a late entry in the books is always included.
"""

import json
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


class ClosingStatus:
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CLOSED_ELSEWHERE = "closed_elsewhere"  # the year was closed in another program


class YearEndClosing(Base):
    __tablename__ = "year_end_closings"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    fiscal_year_id = Column(
        Integer, ForeignKey("fiscal_years.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    status = Column(String(20), nullable=False, default=ClosingStatus.IN_PROGRESS)
    current_step = Column(Integer, nullable=False, default=1)
    series = Column(String(10), nullable=True)  # verification series of the closing entries (normally B)

    # Choices in the tax step
    pfond_choice = Column(String(10), nullable=False, default="max")  # max | none | custom
    pfond_amount = Column(Numeric(15, 2), nullable=True)  # when custom
    voluntary_reversals = Column(Text, nullable=True)  # JSON: fund account numbers reversed early
    # Added to what the accounts show, not instead of it
    non_deductible_extra = Column(Numeric(15, 2), nullable=True)
    tax_free_extra = Column(Numeric(15, 2), nullable=True)
    excluded_tax_accounts = Column(Text, nullable=True)  # JSON: detected accounts that should not count
    pension_base_override = Column(Numeric(15, 2), nullable=True)  # base for särskild löneskatt
    previous_loss_override = Column(Numeric(15, 2), nullable=True)
    # Sole trader (NE): amounts only known from last year's tax return
    ne_fund_reversal = Column(Numeric(15, 2), nullable=True)  # R32
    ne_previous_self_employment_deduction = Column(Numeric(15, 2), nullable=True)  # R40
    ne_assessed_contributions = Column(Numeric(15, 2), nullable=True)  # R41
    # tax_rates.CONTRIBUTION_CATEGORIES; empty = suggested from the owner's birth year (R43)
    ne_contribution_category = Column(String(20), nullable=True)
    # Förenklat årsbokslut (else an ordinary one); empty = suggested from the turnover
    ne_simplified_accounts = Column(Boolean, nullable=True)

    acknowledgements = Column(Text, nullable=True)  # JSON: [{code, note, user, at}]

    # What the closing booked (JSON lists of verification ids)
    verification_ids = Column(Text, nullable=True)  # closing entries in the closed year
    next_year_verification_ids = Column(Text, nullable=True)  # reversals and transfers on day 1
    cutoff_verification_ids = Column(Text, nullable=True)  # cash method: unpaid invoices at year end
    all_verification_ids = Column(Text, nullable=True)  # everything the closing ever booked, reversals included
    period_lock_id = Column(Integer, nullable=True)  # the lock the closing added, removed on reopen
    summary = Column(Text, nullable=True)  # JSON snapshot of the tax computation at completion

    completed_at = Column(DateTime, nullable=True)
    completed_by = Column(String(255), nullable=True)

    declaration_filed_on = Column(Date, nullable=True)  # INK2 / NE marked as filed
    annual_report_filed_on = Column(Date, nullable=True)  # årsredovisning (AB)

    # Vinstdisposition after the årsstämma (AB)
    meeting_date = Column(Date, nullable=True)
    dividend = Column(Numeric(15, 2), nullable=True)
    appropriation_verification_id = Column(Integer, ForeignKey("verifications.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    fiscal_year = relationship("FiscalYear")
    adjustments = relationship(
        "YearEndAdjustment",
        back_populates="closing",
        cascade="all, delete-orphan",
        order_by="YearEndAdjustment.sort_order, YearEndAdjustment.id",
    )
    reconciliations = relationship("YearEndReconciliation", back_populates="closing", cascade="all, delete-orphan")
    checklist_items = relationship("YearEndChecklistItem", back_populates="closing", cascade="all, delete-orphan")
    events = relationship(
        "YearEndClosingEvent",
        back_populates="closing",
        cascade="all, delete-orphan",
        order_by="YearEndClosingEvent.id",
    )

    # JSON helpers
    @staticmethod
    def _load(value: str | None, default):
        if not value:
            return default
        try:
            return json.loads(value)
        except ValueError:
            return default

    def get_list(self, field: str) -> list:
        return self._load(getattr(self, field), [])

    def set_list(self, field: str, values: list) -> None:
        setattr(self, field, json.dumps(values, ensure_ascii=False) if values else None)

    def get_summary(self) -> dict:
        return self._load(self.summary, {})

    def __repr__(self):
        return f"<YearEndClosing fy={self.fiscal_year_id} {self.status}>"


class YearEndAdjustment(Base):
    """An accrual or other adjustment entered in step 2 (periodisering m.m.)."""

    __tablename__ = "year_end_adjustments"

    id = Column(Integer, primary_key=True)
    closing_id = Column(Integer, ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(30), nullable=False)  # see year_end_closing_service.ADJUSTMENT_KINDS
    description = Column(String(255), nullable=False)
    debit_account = Column(Integer, nullable=False)
    credit_account = Column(Integer, nullable=False)
    # The amount; for vacation pay and inventory the balance the account should have
    amount = Column(Numeric(15, 2), nullable=False)
    reverse_next_year = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)
    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    closing = relationship("YearEndClosing", back_populates="adjustments")


class YearEndReconciliation(Base):
    """The balance of an account according to the underlying document (bank statement, tax account)."""

    __tablename__ = "year_end_reconciliations"
    __table_args__ = (UniqueConstraint("closing_id", "account_number", name="uq_year_end_reconciliation"),)

    id = Column(Integer, primary_key=True)
    closing_id = Column(Integer, ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False, index=True)
    account_number = Column(Integer, nullable=False)
    statement_balance = Column(Numeric(15, 2), nullable=True)
    note = Column(Text, nullable=True)
    updated_by = Column(String(255), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    closing = relationship("YearEndClosing", back_populates="reconciliations")


class YearEndChecklistItem(Base):
    """A point the user has gone through by hand (done or not applicable)."""

    __tablename__ = "year_end_checklist_items"
    __table_args__ = (UniqueConstraint("closing_id", "key", name="uq_year_end_checklist_item"),)

    id = Column(Integer, primary_key=True)
    closing_id = Column(Integer, ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False, index=True)
    key = Column(String(50), nullable=False)
    status = Column(String(20), nullable=False, default="open")  # open | done | not_applicable
    note = Column(Text, nullable=True)
    updated_by = Column(String(255), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    closing = relationship("YearEndClosing", back_populates="checklist_items")


class YearEndClosingEvent(Base):
    """History: started, completed, reopened (with the reason), filed, appropriation."""

    __tablename__ = "year_end_closing_events"

    id = Column(Integer, primary_key=True)
    closing_id = Column(Integer, ForeignKey("year_end_closings.id", ondelete="CASCADE"), nullable=False, index=True)
    event = Column(String(30), nullable=False)
    reason = Column(Text, nullable=True)
    details = Column(Text, nullable=True)  # JSON
    user_email = Column(String(255), nullable=True)
    user_name = Column(String(255), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    closing = relationship("YearEndClosing", back_populates="events")
