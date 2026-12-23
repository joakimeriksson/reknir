"""Groundwork for the year-end closing: company form, opening balances, the
year-end exception to the period lock, posting from code, and reports that do
not count 8999 as a cost."""

from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account, AccountType
from app.models.company import CompanyForm
from app.models.fiscal_year import FiscalYear
from app.services import deadline_service, fiscal_year_service, ledger_service
from app.services.ledger_service import PeriodLockedError, PostingLine


@pytest.fixture
def ledger(db_session, test_company_with_fiscal_year):
    company, fy = test_company_with_fiscal_year
    for number, name, kind in [
        (1930, "Bank", AccountType.ASSET),
        (2099, "Årets resultat", AccountType.EQUITY_LIABILITY),
        (2440, "Leverantörsskulder", AccountType.EQUITY_LIABILITY),
        (3001, "Försäljning", AccountType.REVENUE),
        (6110, "Kontorsmaterial", AccountType.COST_OTHER),
    ]:
        db_session.add(
            Account(company_id=company.id, fiscal_year_id=fy.id, account_number=number, name=name, account_type=kind)
        )
    db_session.commit()
    return company, fy


def _post(db, company, fy, when, lines, **kw):
    return ledger_service.post_verification(
        db,
        company_id=company.id,
        fiscal_year=fy,
        series="A",
        transaction_date=when,
        description="test",
        lines=lines,
        **kw,
    )


def _year(db, company, year):
    fy = FiscalYear(
        company_id=company.id, year=year, label=str(year), start_date=date(year, 1, 1), end_date=date(year, 12, 31)
    )
    db.add(fy)
    db.commit()
    return fy


# ---------------------------------------------------------------------------
# company form
# ---------------------------------------------------------------------------


def test_company_form_is_saved_and_suggested(client, admin_auth_headers, auth_headers, test_company):
    r = client.patch(f"/api/companies/{test_company.id}", json={"company_form": "sole_trader"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["company_form"] == "sole_trader"

    body = {
        "name": "Nytt AB",
        "org_number": "559912-3456",
        "fiscal_year_start": "2026-01-01",
        "fiscal_year_end": "2026-12-31",
    }
    created = client.post("/api/companies/", json=body, headers=admin_auth_headers)
    assert created.status_code == 201, created.text
    assert created.json()["company_form"] == "limited_company"

    bad = client.patch(f"/api/companies/{test_company.id}", json={"company_form": "partnership"}, headers=auth_headers)
    assert bad.status_code == 422


def test_deadlines_follow_the_company_form(db_session, test_company_with_fiscal_year):
    company, fy = test_company_with_fiscal_year  # org number 123456-7890 says nothing about the form
    assert not [
        d for d in deadline_service.upcoming_deadlines(db_session, company, today=date(2026, 3, 1)) if d.kind != "vat"
    ]

    company.company_form = CompanyForm.SOLE_TRADER
    db_session.commit()
    annual = [
        d for d in deadline_service.upcoming_deadlines(db_session, company, today=date(2026, 3, 1)) if d.kind != "vat"
    ]
    assert [(d.kind, d.due) for d in annual] == [("ne", date(2026, 5, 4))]  # 2 May 2026 is a Saturday

    company.company_form = CompanyForm.LIMITED_COMPANY
    db_session.commit()
    kinds = {d.kind: d.due for d in deadline_service.upcoming_deadlines(db_session, company, today=date(2026, 3, 1))}
    assert kinds["ink2"] == date(2026, 7, 1) and kinds["annual_meeting"] == date(2026, 6, 30)
    assert "ne" not in kinds


# ---------------------------------------------------------------------------
# posting from code and the year-end exception to the period lock
# ---------------------------------------------------------------------------


def test_post_verification_numbers_creates_accounts_and_updates_balances(db_session, ledger):
    company, fy = ledger
    v = _post(
        db_session,
        company,
        fy,
        date(2025, 12, 31),
        [PostingLine(7832, debit=Decimal("100")), PostingLine(1229, credit=Decimal("100"))],
    )
    assert v.verification_number == 1 and len(v.transaction_lines) == 2
    created = db_session.query(Account).filter_by(fiscal_year_id=fy.id, account_number=1229).one()
    assert created.name.startswith("Ackumulerade avskrivningar") and created.account_type == AccountType.ASSET
    assert created.current_balance == Decimal("-100")

    with pytest.raises(ValueError, match="balanserar inte"):
        _post(db_session, company, fy, date(2025, 12, 31), [PostingLine(6110, debit=Decimal("1"))])
    with pytest.raises(ValueError, match="utanför"):
        _post(
            db_session,
            company,
            fy,
            date(2026, 1, 1),
            [PostingLine(6110, debit=Decimal("1")), PostingLine(1930, credit=Decimal("1"))],
        )


def test_year_end_entries_pass_a_vat_lock_only_on_the_year_boundary(db_session, ledger):
    company, fy = ledger
    ledger_service.lock_period(db_session, company.id, date(2025, 12, 31), None, "Moms Q4 deklarerad")
    lines = [PostingLine(6110, debit=Decimal("50")), PostingLine(2440, credit=Decimal("50"))]

    with pytest.raises(PeriodLockedError):
        _post(db_session, company, fy, date(2025, 12, 31), lines)
    with pytest.raises(PeriodLockedError):
        _post(db_session, company, fy, date(2025, 12, 30), lines, year_end=True)
    v = _post(db_session, company, fy, date(2025, 12, 31), lines, year_end=True)
    assert v.transaction_date == date(2025, 12, 31)


# ---------------------------------------------------------------------------
# opening balances
# ---------------------------------------------------------------------------


def test_copy_chart_carries_closing_balances(client, auth_headers, db_session, ledger):
    company, fy = ledger
    _post(
        db_session,
        company,
        fy,
        date(2025, 6, 1),
        [PostingLine(1930, debit=Decimal("1000")), PostingLine(3001, credit=Decimal("1000"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 12, 31),
        [PostingLine(8999, debit=Decimal("1000")), PostingLine(2099, credit=Decimal("1000"))],
    )
    db_session.commit()
    next_year = _year(db_session, company, 2026)

    r = client.post(f"/api/fiscal-years/{next_year.id}/copy-chart-of-accounts", headers=auth_headers)
    assert r.status_code == 200, r.text
    accounts = {a.account_number: a for a in db_session.query(Account).filter_by(fiscal_year_id=next_year.id)}
    assert accounts[1930].opening_balance == Decimal("1000") and accounts[1930].current_balance == Decimal("1000")
    assert accounts[2099].opening_balance == Decimal("-1000")
    assert accounts[3001].opening_balance == 0 and accounts[8999].opening_balance == 0

    check = client.get(f"/api/fiscal-years/{next_year.id}/opening-balance-check", headers=auth_headers).json()
    assert check["differences"] == []


def test_copy_chart_requires_login(client, ledger):
    _, fy = ledger
    assert client.post(f"/api/fiscal-years/{fy.id}/copy-chart-of-accounts").status_code == 401


def test_late_correction_is_carried_again(client, auth_headers, db_session, ledger):
    company, fy = ledger
    next_year = _year(db_session, company, 2026)
    fiscal_year_service.copy_chart_of_accounts(db_session, next_year, fy)
    db_session.commit()
    # something posted in the new year already
    _post(
        db_session,
        company,
        next_year,
        date(2026, 1, 10),
        [PostingLine(6110, debit=Decimal("10")), PostingLine(1930, credit=Decimal("10"))],
    )
    # a late entry in the old year changes its UB
    _post(
        db_session,
        company,
        fy,
        date(2025, 12, 31),
        [PostingLine(1930, debit=Decimal("200")), PostingLine(3001, credit=Decimal("200"))],
    )
    db_session.commit()

    check = client.get(f"/api/fiscal-years/{next_year.id}/opening-balance-check", headers=auth_headers).json()
    assert [(d["account_number"], d["difference"]) for d in check["differences"]] == [(1930, 200.0)]

    r = client.post(f"/api/fiscal-years/{next_year.id}/carry-opening-balances", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["accounts_updated"] == [1930]
    bank = db_session.query(Account).filter_by(fiscal_year_id=next_year.id, account_number=1930).one()
    db_session.refresh(bank)
    assert bank.opening_balance == Decimal("200") and bank.current_balance == Decimal("190")


def test_ensure_next_fiscal_year(db_session, ledger):
    company, fy = ledger
    nxt, created = fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    assert created and (nxt.start_date, nxt.end_date, nxt.label) == (date(2026, 1, 1), date(2026, 12, 31), "2026")
    assert db_session.query(Account).filter_by(fiscal_year_id=nxt.id).count() == 5
    again, created_again = fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    assert again.id == nxt.id and not created_again

    broken = FiscalYear(
        company_id=company.id, year=2027, label="2027/2028", start_date=date(2027, 5, 1), end_date=date(2028, 4, 30)
    )
    db_session.add(broken)
    db_session.flush()
    following, _ = fiscal_year_service.ensure_next_fiscal_year(db_session, broken)
    assert (following.start_date, following.end_date, following.label) == (
        date(2028, 5, 1),
        date(2029, 4, 30),
        "2028/2029",
    )


# ---------------------------------------------------------------------------
# reports
# ---------------------------------------------------------------------------


def test_reports_after_the_result_is_booked_to_equity(client, auth_headers, db_session, ledger):
    company, fy = ledger
    _post(
        db_session,
        company,
        fy,
        date(2025, 3, 1),
        [PostingLine(1930, debit=Decimal("1000")), PostingLine(3001, credit=Decimal("1000"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 3, 2),
        [PostingLine(6110, debit=Decimal("300")), PostingLine(1930, credit=Decimal("300"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 12, 31),
        [PostingLine(8999, debit=Decimal("700")), PostingLine(2099, credit=Decimal("700"))],
    )
    db_session.commit()
    params = {"company_id": company.id, "fiscal_year_id": fy.id}

    income = client.get("/api/reports/income-statement", params=params, headers=auth_headers).json()
    assert income["profit_loss"] == 700
    assert 8999 not in [a["account_number"] for a in income["expenses"]["accounts"]]

    balance = client.get("/api/reports/balance-sheet", params=params, headers=auth_headers).json()
    assert balance["balanced"]
    assert balance["current_year_result"] == 0 and balance["result_booked_to_equity"] == 700
    assert {a["account_number"]: a["balance"] for a in balance["equity"]["accounts"]}[2099] == 700

    monthly = client.get(
        "/api/reports/monthly-statistics", params={"company_id": company.id, "year": 2025}, headers=auth_headers
    ).json()
    assert monthly["ytd_totals"]["profit"] == 700
