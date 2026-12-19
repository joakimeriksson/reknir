"""Tax rates and amounts per tax year, as published by Skatteverket.

What the year-end closing needs to estimate the income tax and fill in the tax
return: bolagsskatt, statslåneräntan (for the schablonintäkt on
periodiseringsfonder), prisbasbeloppet, egenavgifter and arbetsgivaravgifter.

The tax year (beskattningsår) is named after the calendar year in which the
fiscal year ends. A year missing from the table gets the latest known year's
values with ``estimated=True``, so a closing still works but tells the user that
the rates should be checked. Add a row every December.

Sources: Skatteverket "Belopp och procent", Riksgälden (statslåneräntan), the
government's decision on prisbasbeloppet.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_DOWN, Decimal


@dataclass(frozen=True)
class TaxRates:
    year: int
    corporate_tax_rate: Decimal  # bolagsskatt
    # Statslåneräntan at the end of November the year before the tax year
    government_borrowing_rate: Decimal
    price_base_amount: int  # prisbasbelopp
    self_employment_contribution_rate: Decimal  # egenavgifter, full rate
    employer_contribution_rate: Decimal  # arbetsgivaravgifter, full rate
    estimated: bool = False

    # The schablonintäkt on periodiseringsfonder uses statslåneräntan, but never
    # less than 0.5 per cent (Skatteverket: "Statslåneräntan ska alltid vara
    # lägst 0,5 procent vid beräkningen").
    @property
    def schablon_rate(self) -> Decimal:
        return max(self.government_borrowing_rate, Decimal("0.005"))

    @property
    def half_price_base_amount(self) -> int:
        """Inventarier of mindre värde: cost below half a prisbasbelopp may be expensed directly."""
        return self.price_base_amount // 2

    def as_dict(self) -> dict:
        return {
            "year": self.year,
            "corporate_tax_rate": str(self.corporate_tax_rate),
            "government_borrowing_rate": str(self.government_borrowing_rate),
            "schablon_rate": str(self.schablon_rate),
            "price_base_amount": self.price_base_amount,
            "half_price_base_amount": self.half_price_base_amount,
            "self_employment_contribution_rate": str(self.self_employment_contribution_rate),
            "employer_contribution_rate": str(self.employer_contribution_rate),
            "estimated": self.estimated,
        }


_D = Decimal

RATES: dict[int, TaxRates] = {
    rates.year: rates
    for rates in [
        TaxRates(2023, _D("0.206"), _D("0.0194"), 52_500, _D("0.2897"), _D("0.3142")),
        TaxRates(2024, _D("0.206"), _D("0.0262"), 57_300, _D("0.2897"), _D("0.3142")),
        TaxRates(2025, _D("0.206"), _D("0.0196"), 58_800, _D("0.2897"), _D("0.3142")),
        TaxRates(2026, _D("0.206"), _D("0.0255"), 59_200, _D("0.2897"), _D("0.3142")),
        TaxRates(2027, _D("0.206"), _D("0.0288"), 59_600, _D("0.2897"), _D("0.3142")),
    ]
}

# Schablonavdrag for egenavgifter in the NE appendix (R43): 25 % of the surplus
SELF_EMPLOYMENT_DEDUCTION_RATE = Decimal("0.25")


def rates_for_year(year: int) -> TaxRates:
    if year in RATES:
        return RATES[year]
    known = sorted(RATES)
    nearest = known[-1] if year > known[-1] else known[0]
    return replace(RATES[nearest], year=year, estimated=True)


def rates_for_fiscal_year_end(end_date: date) -> TaxRates:
    """The tax year is named after the calendar year in which the fiscal year ends."""
    return rates_for_year(end_date.year)


def k2_accrual_threshold(fiscal_year_start: date) -> int:
    """Below this amount per item a K2 company does not have to accrue (förenklingsregel).

    5 000 kr; 7 000 kr for fiscal years starting 2026 or later.
    """
    return 7_000 if fiscal_year_start >= date(2026, 1, 1) else 5_000


def round_down_to_ten(amount: Decimal) -> Decimal:
    """Beskattningsbar inkomst for a legal person is rounded down to whole tens of kronor."""
    if amount <= 0:
        return Decimal("0")
    return (amount / 10).quantize(Decimal("1"), rounding=ROUND_DOWN) * 10


def corporate_tax(taxable_income: Decimal, rates: TaxRates) -> Decimal:
    """Bolagsskatt on a taxable income, in whole kronor (rounded down)."""
    base = round_down_to_ten(taxable_income)
    return (base * rates.corporate_tax_rate).quantize(Decimal("1"), rounding=ROUND_DOWN)
