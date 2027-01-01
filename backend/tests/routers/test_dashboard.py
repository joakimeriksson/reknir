"""Tests for the figures on the dashboard overview."""

from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account, AccountType
from app.models.expense import Expense, ExpenseStatus
from app.models.fiscal_year import FiscalYear


@pytest.fixture
def bank_account_per_year(db_session, test_company) -> dict[str, FiscalYear]:
    """Account 1930 in three fiscal years with a different balance in each, oldest first."""
    today = date.today()
    balances = {today.year - 2: "1222738.19", today.year - 1: "1916129.13", today.year: "1836299.13"}
    years = {}
    for year, balance in balances.items():
        fiscal_year = FiscalYear(
            company_id=test_company.id,
            year=year,
            label=str(year),
            start_date=date(year, 1, 1),
            end_date=date(year, 12, 31),
            is_closed=year < today.year,
        )
        db_session.add(fiscal_year)
        db_session.flush()
        db_session.add(
            Account(
                company_id=test_company.id,
                fiscal_year_id=fiscal_year.id,
                account_number=1930,
                name="Företagskonto",
                account_type=AccountType.ASSET,
                opening_balance=Decimal("0"),
                current_balance=Decimal(balance),
            )
        )
        years[balance] = fiscal_year
    db_session.commit()
    return years


def test_liquidity_is_the_balance_of_the_chosen_year(client, auth_headers, test_company, bank_account_per_year):
    for balance, fiscal_year in bank_account_per_year.items():
        r = client.get(
            "/api/dashboard/overview",
            params={"company_id": test_company.id, "fiscal_year_id": fiscal_year.id},
            headers=auth_headers,
        )
        assert r.status_code == 200, r.text
        assert r.json()["liquidity"] == float(balance), fiscal_year.label


def test_liquidity_defaults_to_the_current_year(client, auth_headers, test_company, bank_account_per_year):
    r = client.get("/api/dashboard/overview", params={"company_id": test_company.id}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["liquidity"] == 1836299.13


def test_expenses_that_are_not_paid_out_are_counted(
    client, auth_headers, db_session, test_company, bank_account_per_year
):
    """Submitted and approved ones, with the VAT: that is what the employee gets."""
    for status, amount in zip(ExpenseStatus, (1, 20, 300, 4000, 50000), strict=True):
        db_session.add(
            Expense(
                company_id=test_company.id,
                employee_name="Anna",
                expense_date=date.today(),
                description="Taxi",
                amount=Decimal(amount),
                vat_amount=Decimal("0.10"),
                status=status,
            )
        )
    db_session.commit()

    r = client.get("/api/dashboard/overview", params={"company_id": test_company.id}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["pending_expenses"] == {"count": 2, "amount": 320.0}
