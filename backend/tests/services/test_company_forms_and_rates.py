"""Company form profiles, the org-number suggestion, and the tax rates table."""

from datetime import date
from decimal import Decimal

from app.models.company import CompanyForm
from app.services import company_forms, tax_rates


def test_suggestion_only_where_the_number_is_certain():
    assert company_forms.suggest_company_form("556677-8899") == CompanyForm.LIMITED_COMPANY
    assert company_forms.suggest_company_form("5566778899") == CompanyForm.LIMITED_COMPANY
    # a personnummer (month in the third and fourth digit) belongs to a sole trader
    assert company_forms.suggest_company_form("850312-1234") == CompanyForm.SOLE_TRADER
    assert company_forms.suggest_company_form("19850312-1234") == CompanyForm.SOLE_TRADER
    # handelsbolag (9), ekonomisk förening (7) and unknown groups are not guessed
    assert company_forms.suggest_company_form("969712-3456") is None
    assert company_forms.suggest_company_form("769612-3456") is None
    assert company_forms.suggest_company_form("123456-7890") is None
    assert company_forms.suggest_company_form("") is None
    assert company_forms.suggest_company_form(None) is None


def test_profiles_describe_how_the_year_is_closed():
    ab = company_forms.profile_for(CompanyForm.LIMITED_COMPANY)
    assert (ab.result_account, ab.carried_result_account, ab.carry_accounts) == (2099, 2098, (2099, 2099))
    assert ab.books_income_tax and ab.periodiseringsfond_in_books and ab.has_profit_appropriation
    assert ab.periodiseringsfond_max_rate == Decimal("0.25")
    assert ab.tax_return == "INK2"

    ef = company_forms.profile_for("sole_trader")
    assert (ef.result_account, ef.carried_result_account, ef.carry_accounts) == (2019, 2010, (2011, 2019))
    assert not ef.books_income_tax and not ef.periodiseringsfond_in_books
    assert ef.periodiseringsfond_max_rate == Decimal("0.30")
    assert ef.requires_calendar_year and ef.tax_return == "NE"

    assert company_forms.profile_for(None) is None


def test_corporate_tax_rounds_the_income_down_to_tens():
    rates = tax_rates.rates_for_year(2025)
    assert tax_rates.round_down_to_ten(Decimal("173549")) == Decimal("173540")
    assert tax_rates.corporate_tax(Decimal("173549"), rates) == Decimal("35749")  # 173 540 x 20,6 %
    assert tax_rates.corporate_tax(Decimal("-5000"), rates) == Decimal("0")


def test_rates_table_and_fallback():
    assert tax_rates.rates_for_year(2025).government_borrowing_rate == Decimal("0.0196")
    assert tax_rates.rates_for_year(2026).government_borrowing_rate == Decimal("0.0255")
    assert tax_rates.rates_for_year(2026).price_base_amount == 59_200
    assert tax_rates.rates_for_year(2025).half_price_base_amount == 29_400
    assert tax_rates.rates_for_fiscal_year_end(date(2026, 4, 30)).year == 2026
    assert not tax_rates.rates_for_year(2026).estimated

    later = tax_rates.rates_for_year(2031)
    assert later.estimated and later.year == 2031
    assert later.corporate_tax_rate == tax_rates.RATES[max(tax_rates.RATES)].corporate_tax_rate


def test_schablon_rate_has_a_floor_of_half_a_percent():
    low = tax_rates.TaxRates(2022, Decimal("0.206"), Decimal("0.0023"), 48_300, Decimal("0.2897"), Decimal("0.3142"))
    assert low.schablon_rate == Decimal("0.005")
    assert tax_rates.rates_for_year(2025).schablon_rate == Decimal("0.0196")


def test_accrual_limit_per_company_form_and_year():
    """The K2 limit is 7 000 kr from 2026 and for a new company's extended first year."""
    d = date
    for follows_k2, start, end, first_year, expected in [
        (True, d(2025, 1, 1), d(2025, 12, 31), False, 5_000),
        (True, d(2025, 7, 1), d(2026, 6, 30), False, 5_000),
        (True, d(2026, 1, 1), d(2026, 12, 31), False, 7_000),
        # started after 30 June 2025 with an extended year that ends 2026-12-31 or later
        (True, d(2025, 9, 1), d(2026, 12, 31), True, 7_000),
        (True, d(2025, 6, 30), d(2026, 12, 31), True, 5_000),
        (True, d(2025, 7, 15), d(2026, 11, 30), True, 5_000),
        # an extended year in a company that already existed
        (True, d(2025, 9, 1), d(2026, 12, 31), False, 5_000),
        # enskild firma: 5 000 kr whatever the year
        (False, d(2025, 1, 1), d(2025, 12, 31), False, 5_000),
        (False, d(2026, 1, 1), d(2026, 12, 31), False, 5_000),
    ]:
        assert tax_rates.accrual_limit(follows_k2, start, end, first_year) == expected, (follows_k2, start, end)
    assert company_forms.LIMITED_COMPANY.follows_k2 is True
    assert company_forms.SOLE_TRADER.follows_k2 is False


def test_owner_birth_year_from_the_organisation_number():
    today = date(2026, 12, 20)
    assert company_forms.owner_birth_year("850312-1234", today) == 1985
    assert company_forms.owner_birth_year("050312-1234", today) == 2005
    assert company_forms.owner_birth_year("19370312-1234", today) == 1937
    assert company_forms.owner_birth_year("559123-4567", today) is None  # an aktiebolag
    assert company_forms.owner_birth_year(None, today) is None


def test_contribution_category_by_birth_year():
    """Skatteverket's table for 2025 and 2026: born 1938-1958 pay only ålderspensionsavgift."""
    suggest = tax_rates.suggested_contribution_category
    for tax_year in (2025, 2026):
        assert suggest(1959, tax_year) == "full"
        assert suggest(1958, tax_year) == "pension_only"
        assert suggest(1938, tax_year) == "pension_only"
        assert suggest(1937, tax_year) == "none"
    assert suggest(1959, 2027) == "pension_only"  # 67 when 2027 began
    assert suggest(None, 2026) is None and suggest(1950, 2024) is None


def test_contribution_deduction_per_category_and_floor():
    def deduction(surplus, key):
        return tax_rates.contribution_deduction(Decimal(surplus), tax_rates.CONTRIBUTION_CATEGORIES[key])

    assert deduction("16855", "full") == 4213
    assert deduction("16855", "pension_only") == 1685
    assert deduction("16855", "passive") == 3371
    assert deduction("16855", "none") == 0
    # no contributions are charged on less than 1 000 kr, so nothing is deducted
    assert deduction("999", "full") == 0 and deduction("1000", "full") == 250
    assert deduction("-5000", "full") == 0
