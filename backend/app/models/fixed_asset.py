"""Fixed asset register (anläggningsregister).

Every asset that is depreciated over several years: what it cost, when it was
bought, how long it is used and which accounts it lives on. Depreciation is
linear, month by month from the month of acquisition, and is booked in the
year-end closing; ``FixedAssetDepreciation`` records what has been booked for
each fiscal year so the register always matches the ledger.
"""

from sqlalchemy import (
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
from sqlalchemy.sql import func

from app.database import Base


class FixedAsset(Base):
    __tablename__ = "fixed_assets"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)

    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(30), nullable=False)  # see fixed_asset_service.CATEGORIES

    # BAS accounts: the asset (e.g. 1220), its accumulated depreciation (1229) and the cost (7832)
    asset_account = Column(Integer, nullable=False)
    accumulated_account = Column(Integer, nullable=False)
    expense_account = Column(Integer, nullable=False)

    acquisition_date = Column(Date, nullable=False)
    acquisition_cost = Column(Numeric(15, 2), nullable=False)  # anskaffningsvärde, excluding VAT
    residual_value = Column(Numeric(15, 2), nullable=False, default=0)  # restvärde
    useful_life_months = Column(Integer, nullable=False, default=60)  # nyttjandeperiod

    # For an asset taken over from another program: depreciation made there up to a date
    opening_accumulated_depreciation = Column(Numeric(15, 2), nullable=False, default=0)
    opening_accumulated_as_of = Column(Date, nullable=True)

    purchase_verification_id = Column(Integer, ForeignKey("verifications.id", ondelete="SET NULL"), nullable=True)

    # Sold or scrapped (avyttrad / utrangerad)
    disposed_date = Column(Date, nullable=True)
    disposal_amount = Column(Numeric(15, 2), nullable=True)
    disposal_verification_id = Column(Integer, ForeignKey("verifications.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(DateTime, server_default=func.now(), nullable=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)

    depreciations = relationship(
        "FixedAssetDepreciation", back_populates="asset", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self):
        return f"<FixedAsset {self.name} {self.acquisition_cost}>"


class FixedAssetDepreciation(Base):
    """Depreciation booked for one asset in one fiscal year."""

    __tablename__ = "fixed_asset_depreciations"
    __table_args__ = (UniqueConstraint("asset_id", "fiscal_year_id", name="uq_fixed_asset_depreciation_year"),)

    id = Column(Integer, primary_key=True)
    asset_id = Column(Integer, ForeignKey("fixed_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    fiscal_year_id = Column(Integer, ForeignKey("fiscal_years.id", ondelete="CASCADE"), nullable=False)
    amount = Column(Numeric(15, 2), nullable=False)
    verification_id = Column(Integer, ForeignKey("verifications.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, server_default=func.now(), nullable=False)

    asset = relationship("FixedAsset", back_populates="depreciations")
