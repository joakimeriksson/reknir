"""Which accounts are adjusted in the tax return, and BAS accounts to the rows of the NE appendix."""

from datetime import date
from decimal import Decimal

import pytest

from app.services import tax_accounts, tax_rates
from app.services.ne_mapping import ne_rows, result_row

D = Decimal


@pytest.mark.parametrize(
    "number, name, expected",
    [
        (6072, "Representation, ej avdragsgill", True),
        (6072, "Representation", True),
        (6072, "Representation, avdragsgill", False),
        (6072, "Traktamente, skattefri del", False),  # Reknir's own chart
        (8423, "Räntekostnader för skatter och avgifter", True),
        (8400, "Kostnadsränta skattekonto", True),
        (8400, "Räntekostnader, checkkredit", False),
        (6990, "Böter (ej avdragsgilla)", True),
        (6110, "Kontorsmaterial", False),
        (1930, "Ej avdragsgill", False),
    ],
)
def test_non_deductible_by_number_and_name(number, name, expected):
    assert tax_accounts.is_non_deductible(number, name) is expected


@pytest.mark.parametrize(
    "number, name, expected",
    [
        (8314, "Skattefria ränteintäkter", True),
        (8300, "Intäktsränta skattekonto", True),
        (8300, "Ränteintäkter, bankkonton", False),
        (6072, "Traktamente, skattefri del", False),
    ],
)
def test_tax_free_by_number_and_name(number, name, expected):
    assert tax_accounts.is_tax_free(number, name) is expected


def test_fund_uplift_follows_when_the_tax_year_began():
    assert tax_rates.fund_uplift_rate(date(2018, 7, 1)) == D("0.06")
    assert tax_rates.fund_uplift_rate(date(2019, 1, 1)) == D("0.04")
    assert tax_rates.fund_uplift_rate(date(2020, 7, 1)) == D("0.04")
    assert tax_rates.fund_uplift_rate(date(2021, 1, 1)) == 0


def test_length_of_a_fiscal_year():
    assert tax_rates.months_in_year(date(2026, 1, 1), date(2026, 12, 31)) == 12
    assert tax_rates.months_in_year(date(2025, 7, 1), date(2026, 12, 31)) == 18
    assert tax_rates.months_in_year(date(2026, 9, 16), date(2026, 12, 31)) == D("3.5")
    rates = tax_rates.rates_for_year(2026)
    # Skatteverket's example: 2,55 % of 400 000 is 10 200
    assert tax_rates.fund_schablon_income(D(400000), rates, date(2026, 1, 1), date(2026, 12, 31)) == 10200


@pytest.mark.parametrize(
    "number, balance, row",
    [
        (3001, -1, "R1"),
        (3850, -1, "R4"),
        (3980, -1, "R2"),
        (4010, 1, "R5"),
        (7740, 1, "R8"),
        (7770, 1, "R9"),
        (7832, 1, "R10"),
        (7840, 1, "R9"),
        (7973, 1, "R8"),
        (8270, 1, "R8"),
        (8330, -1, "R4"),
        (8330, 1, "R8"),
        (8400, 1, "R8"),
    ],
)
def test_ne_income_statement_follows_the_bas_table(number, balance, row):
    assert result_row(number, "", True, D(balance)) == row


def test_every_result_account_has_a_row_and_the_form_adds_up():
    balances = {n: D("1.60") if n % 2 else D("-2.70") for n in range(3000, 8990)}
    rows = ne_rows(balances, {}, True, True)
    income = sum(rows[r] for r in ("R1", "R2", "R3", "R4"))
    costs = sum(rows[r] for r in ("R5", "R6", "R7", "R8", "R9", "R10"))
    assert rows["R11"] == income - costs
    assert abs(rows["R11"] + sum(balances.values())) < 10  # only dropped öre


def test_ne_tax_debts_depend_on_the_kind_of_annual_accounts():
    balances = {
        1930: D(10000),
        2611: D(-5000),
        2640: D(6000),
        2710: D(-800),
        2731: D(-700),
        2440: D(-100),
        2460: D(-50),
        2510: D(-400),
        2990: D(-25),
    }
    simplified = ne_rows(balances, {}, True, True)
    assert (simplified["B8"], simplified["B14"], simplified["B15"], simplified["B16"]) == (1000, 1500, 150, 25)
    ordinary = ne_rows(balances, {}, True, False)
    assert (ordinary["B8"], ordinary["B14"], ordinary["B15"], ordinary["B16"]) == (0, 0, 150, 525)
    # the owner's own tax (25xx) is no debt of the firm
    assert simplified["B10"] == ordinary["B10"] == 9325
