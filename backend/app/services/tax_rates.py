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

from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date, timedelta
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

# Särskild löneskatt on pension costs for employees ("särskild löneskatt med
# 24,26 procent på pensionskostnader", Skatteverket)
PENSION_TAX_RATE = _D("0.2426")

# "Om omsättningen i den enskilda firman normalt uppgår till högst 3 miljoner
# kronor får firman upprätta ett förenklat årsbokslut" (Skatteverket, SKV 282)
SIMPLIFIED_ACCOUNTS_TURNOVER = _D("3000000")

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


def fund_uplift_rate(tax_year_start: date) -> Decimal:
    """How much more than the booked amount a returned periodiseringsfond is taxed at.

    It depends on when the tax year of the allocation began (Skatteverket,
    "Periodiseringsfond" for aktiebolag): before 2019 106 %, 2019-2020 104 %,
    later 100 %.
    """
    if tax_year_start < date(2019, 1, 1):
        return Decimal("0.06")
    if tax_year_start < date(2021, 1, 1):
        return Decimal("0.04")
    return Decimal("0")


def months_in_year(start: date, end: date) -> Decimal:
    """The length of a fiscal year in months; a part of a month counts by its days."""
    next_day = end + timedelta(days=1)
    months = Decimal((next_day.year - start.year) * 12 + next_day.month - start.month)
    months += Decimal(next_day.day - 1) / monthrange(next_day.year, next_day.month)[1]
    return months - Decimal(start.day - 1) / monthrange(start.year, start.month)[1]


def fund_schablon_income(funds: Decimal, rates: TaxRates, start: date, end: date) -> Decimal:
    """Schablonintäkt on the funds at the start of the year, in whole kronor (rounded down).

    "Om beskattningsåret är längre eller kortare än tolv månader ska
    schablonintäkten justeras i motsvarande mån" (Skatteverket).
    """
    income = funds * rates.schablon_rate * months_in_year(start, end) / 12
    return income.quantize(Decimal("1"), rounding=ROUND_DOWN)


def rates_for_year(year: int) -> TaxRates:
    if year in RATES:
        return RATES[year]
    known = sorted(RATES)
    nearest = known[-1] if year > known[-1] else known[0]
    return replace(RATES[nearest], year=year, estimated=True)


def rates_for_fiscal_year_end(end_date: date) -> TaxRates:
    """The tax year is named after the calendar year in which the fiscal year ends."""
    return rates_for_year(end_date.year)


def accrual_limit(follows_k2: bool, start: date, end: date, first_year: bool = False) -> int:
    """An invoice or contract below this amount does not have to be accrued (förenklingsregel).

    The test is the whole invoice, not the part that is moved to the other year.

    K2: 5 000 kr; 7 000 kr for fiscal years starting after 2025, and for a new
    company's extended first year that starts after 30 June 2025 and ends on
    31 December 2026 or later (BFNAR 2025:2, transitional rule 1).

    Sole trader: 5 000 kr (BFNAR 2006:1). An ordinary årsbokslut gets 7 000 kr
    for years starting after 2026 (BFNAR 2026:1), but a firm that keeps to the
    lower limit is right under both rules.
    """
    if not follows_k2:
        return 5_000
    extended = months_in_year(start, end) > 12
    if start > date(2025, 12, 31) or (
        first_year and extended and start > date(2025, 6, 30) and end >= date(2026, 12, 31)
    ):
        return 7_000
    return 5_000


def round_down_to_ten(amount: Decimal) -> Decimal:
    """Beskattningsbar inkomst for a legal person is rounded down to whole tens of kronor."""
    if amount <= 0:
        return Decimal("0")
    return (amount / 10).quantize(Decimal("1"), rounding=ROUND_DOWN) * 10


def corporate_tax(taxable_income: Decimal, rates: TaxRates) -> Decimal:
    """Bolagsskatt on a taxable income, in whole kronor (rounded down)."""
    base = round_down_to_ten(taxable_income)
    return (base * rates.corporate_tax_rate).quantize(Decimal("1"), rounding=ROUND_DOWN)
