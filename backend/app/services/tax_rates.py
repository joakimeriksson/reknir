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


@dataclass(frozen=True)
class ContributionCategory:
    """A row in Skatteverket's table "Avgift och schablonavdrag" for a sole trader."""

    key: str
    label: str
    contribution_rate: Decimal  # egenavgifter, or särskild löneskatt for a passive business
    deduction_rate: Decimal  # schablonavdrag, NE R43


# The same percentages for the income years 2025 and 2026
CONTRIBUTION_CATEGORIES: dict[str, ContributionCategory] = {
    c.key: c
    for c in [
        ContributionCategory("full", "Aktiv firma, full avgift", _D("0.2897"), _D("0.25")),
        ContributionCategory("pension_only", "Aktiv firma, bara ålderspensionsavgift", _D("0.1021"), _D("0.10")),
        ContributionCategory("none", "Aktiv firma, född 1937 eller tidigare", _D("0"), _D("0")),
        ContributionCategory("passive", "Passiv firma, särskild löneskatt", _D("0.2426"), _D("0.20")),
    ]
}

# "Du betalar inte egenavgifter om avgiftsunderlaget understiger 1 000 kronor"
# (Skatteverket). R43 covers the year's contributions, so it is then zero.
CONTRIBUTION_FLOOR = Decimal("1000")


def suggested_contribution_category(birth_year: int | None, tax_year: int) -> str | None:
    """The table's row for an active business by birth year; None when it cannot be told.

    Only the ålderspensionsavgift is paid by someone who had turned 66 (income
    year 2025) or 67 (from 2026) when the year began.
    """
    if birth_year is None or tax_year < 2025:
        return None
    if birth_year <= 1937:
        return "none"
    age_limit = 67 if tax_year >= 2026 else 66
    return "pension_only" if birth_year <= tax_year - 1 - age_limit else "full"


def contribution_deduction(surplus: Decimal, category: ContributionCategory) -> Decimal:
    """NE R43, the schablonavdrag on the surplus in R42, in whole kronor (rounded down)."""
    if surplus < CONTRIBUTION_FLOOR:
        return Decimal("0")
    return (surplus * category.deduction_rate).quantize(Decimal("1"), rounding=ROUND_DOWN)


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
