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


def test_k2_accrual_threshold():
    assert tax_rates.k2_accrual_threshold(date(2025, 1, 1)) == 5_000
    assert tax_rates.k2_accrual_threshold(date(2026, 1, 1)) == 7_000
