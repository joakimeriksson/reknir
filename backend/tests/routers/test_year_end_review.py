"""Problems found in the review of the year-end corrections."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.compliance import PeriodLock
from app.models.expense import Expense, ExpenseStatus
from app.models.fixed_asset import FixedAsset
from app.models.invoice import Invoice
from app.models.verification import TransactionLine
from app.models.year_end_closing import YearEndClosing
from app.services import declaration_service, fiscal_year_service
from app.services.ledger_service import PostingLine
from tests.routers.test_year_end_closing import (  # noqa: F401  (ab and ef are fixtures)
    _account,
    _balances,
    _checks,
    _complete,
    _customer_invoice,
    _next_year,
    _post,
    _prepare,
    _url,
    ab,
    ef,
)

D = Decimal


def _reverse(client, headers, vid, day=None):
    body = {"transaction_date": day} if day else {}
    return client.post(f"/api/verifications/{vid}/reverse", json=body, headers=headers)


def _account_id(db, fy, number):
    return db.query(Account).filter_by(fiscal_year_id=fy.id, account_number=number).one().id


def _lock(db, company, day):
    db.add(PeriodLock(company_id=company.id, locked_through=day, created_at=datetime(2026, 2, 1)))
    db.commit()


def test_invoice_payment_uses_the_bank_account_of_its_year(client, auth_headers, db_session, ef):  # noqa: F811
    """The page sends 1930 of the year that is selected."""
    company, fy = ef
    inv = _customer_invoice(db_session, company, fy, date(2025, 12, 12), "10000", "2500")
    fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    db_session.commit()
    before = _balances(db_session, company, 2025)
    before26 = _balances(db_session, company, 2026)
    body = {"paid_date": "2026-01-10", "bank_account_id": _account_id(db_session, fy, 1930)}
    r = client.post(f"/api/invoices/{inv.id}/mark-paid", json=body, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _balances(db_session, company, 2025) == before
    assert _balances(db_session, company, 2026)[1930] - before26[1930] == 12500


def test_expense_is_booked_and_paid_in_the_right_years(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _account(db_session, company, fy, 2890, "Övriga kortfristiga skulder")
    db_session.commit()
    nxt, _ = fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    db_session.commit()
    from app.services.expense_service import create_expense_verification

    # the accounts are those of 2026, although the expense is from December
    expense = Expense(
        company_id=company.id,
        employee_name="Test",
        expense_date=date(2025, 12, 20),
        description="Papper",
        amount=D("125"),
        vat_amount=D("25"),
        expense_account_id=_account_id(db_session, nxt, 6110),
        vat_account_id=_account_id(db_session, nxt, 2640),
        status=ExpenseStatus.APPROVED,
    )
    db_session.add(expense)
    db_session.commit()
    start25, start26 = _balances(db_session, company, 2025), _balances(db_session, company, 2026)
    v = create_expense_verification(db_session, expense, _account_id(db_session, nxt, 2890))
    expense.verification_id = v.id
    db_session.commit()
    booked25 = _balances(db_session, company, 2025)
    assert booked25[6110] - start25[6110] == 100 and booked25[2890] == -125
    assert _balances(db_session, company, 2026) == start26

    params = {"paid_date": "2026-01-15", "bank_account_id": _account_id(db_session, fy, 1930)}
    r = client.post(f"/api/expenses/{expense.id}/mark-paid", params=params, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _balances(db_session, company, 2025) == booked25
    paid26 = _balances(db_session, company, 2026)
    assert paid26[2890] - start26[2890] == 125 and paid26[1930] - start26[1930] == -125


def test_the_closings_entries_in_the_next_year_are_kept(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    entry = db_session.query(YearEndClosing).one().get_list("next_year_verification_ids")[-1]
    r = _reverse(client, auth_headers, entry, "2026-02-01")
    assert r.status_code == 400 and "2025" in r.json()["detail"]


def test_an_undone_disposal_is_not_brought_back_by_reversing(client, auth_headers, db_session, ab):  # noqa: F811
    asset = db_session.query(FixedAsset).filter_by(name="Bärbar dator").one()
    url = f"/api/fixed-assets/{asset.id}/dispose"
    client.post(url, json={"disposed_date": "2025-07-15", "sale_amount": "1000"}, headers=auth_headers)
    db_session.expire_all()
    r = _reverse(client, auth_headers, asset.disposal_verification_id, "2025-07-16")
    assert r.status_code == 201
    r = _reverse(client, auth_headers, r.json()["id"], "2025-07-17")
    assert r.status_code == 400 and "nytt" in r.json()["detail"]


def test_an_undone_appropriation_is_not_brought_back_by_reversing(
    client,
    auth_headers,
    db_session,
    ab,  # noqa: F811
):
    _, fy = ab
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    body = {"meeting_date": "2026-05-20", "dividend": "60000"}
    r = client.post(_url(fy, "/appropriation"), json=body, headers=auth_headers)
    r = _reverse(client, auth_headers, r.json()["overview"]["appropriation_verification_id"], "2026-05-21")
    assert r.status_code == 201
    assert _reverse(client, auth_headers, r.json()["id"], "2026-05-22").status_code == 400


def test_an_ordinary_correction_can_be_corrected(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    lines = [PostingLine(6110, debit=D("100")), PostingLine(1930, credit=D("100"))]
    v = _post(db_session, company, fy, date(2025, 7, 1), lines)
    db_session.commit()
    r = _reverse(client, auth_headers, v.id, "2025-07-02")
    assert _reverse(client, auth_headers, r.json()["id"], "2025-07-03").status_code == 201


def test_entries_in_a_later_year_do_not_count_as_the_next(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    y27 = _next_year(db_session, company, 2027)
    for number in (2098, 2099):
        _account(db_session, company, y27, number, "x")
    db_session.commit()
    lines = [PostingLine(2099, debit=D("133130")), PostingLine(2098, credit=D("133130"))]
    _post(db_session, company, y27, date(2027, 1, 1), lines)
    db_session.commit()
    _prepare(client, auth_headers, fy)
    plan = client.get(_url(fy, "/plan"), headers=auth_headers).json()
    assert plan["next_year_label"] == "2026" and plan["next_year_start"] == "2026-01-01"
    _complete(client, auth_headers, fy)
    balances = _balances(db_session, company, 2026)
    assert balances[2098] == -133130 and balances[2099] == 0


@pytest.mark.parametrize("count,severity", [(10, "warning"), (60, "blocking")])
def test_many_small_differences_add_up(client, auth_headers, db_session, ab, count, severity):  # noqa: F811
    company, fy = ab
    for _ in range(count):
        lines = [PostingLine(6110, debit=D("100")), PostingLine(1930, credit=D("100"))]
        v = _post(db_session, company, fy, date(2025, 7, 1), lines)
        line = db_session.query(TransactionLine).filter_by(verification_id=v.id).filter(TransactionLine.debit > 0)
        line.one().debit += D("0.05")
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    check = _checks(client, auth_headers, fy)["unbalanced"]
    assert check["severity"] == severity
    assert ("0,50 kr" if count == 10 else "3,00 kr") in check["detail"]


def test_a_loss_can_be_carried_without_free_equity(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _account(db_session, company, fy, 2890, "Övriga kortfristiga skulder")
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 8, 1),
        [PostingLine(5010, debit=D("900000")), PostingLine(2890, credit=D("900000"))],
    )
    db_session.commit()
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    body = {"meeting_date": "2026-05-20", "dividend": "1"}
    assert client.post(_url(fy, "/appropriation"), json=body, headers=auth_headers).status_code == 400
    r = client.post(_url(fy, "/appropriation"), json={**body, "dividend": "0"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _balances(db_session, company, 2026)[2098] == 0


def test_an_acknowledged_warning_comes_back_when_the_amount_changes(
    client,
    auth_headers,
    db_session,
    ab,  # noqa: F811
):
    company, fy = ab
    vat = [PostingLine(6110, debit=D("100")), PostingLine(2640, debit=D("25")), PostingLine(1930, credit=D("125"))]
    _post(db_session, company, fy, date(2025, 11, 1), vat)
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    client.post(_url(fy, "/acknowledgements"), json={"code": "vat", "note": "Görs senare"}, headers=auth_headers)
    assert _checks(client, auth_headers, fy)["vat"]["acknowledged"]["note"] == "Görs senare"
    _post(db_session, company, db_session.merge(fy), date(2025, 11, 2), vat)
    db_session.commit()
    assert _checks(client, auth_headers, fy)["vat"]["acknowledged"] is None


def _cash_year(client, auth_headers, db_session, ef, pay):  # noqa: F811
    company, fy = ef
    inv = _customer_invoice(db_session, company, fy, date(2025, 12, 12), "10000", "2500")
    fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    db_session.commit()
    if pay:
        r = client.post(f"/api/invoices/{inv.id}/mark-paid", json={"paid_date": "2026-01-10"}, headers=auth_headers)
        assert r.status_code == 200, r.text
    client.post(_url(fy, "/start"), headers=auth_headers)
    return company, fy, inv


def test_unpaid_invoices_can_be_booked_after_the_vat_is_declared(client, auth_headers, db_session, ef):  # noqa: F811
    company, fy, inv = _cash_year(client, auth_headers, db_session, ef, pay=True)
    before = _balances(db_session, company, 2025)
    _lock(db_session, company, date(2026, 1, 31))
    url = _url(fy, "/cash-method-cutoff")
    assert client.get(_url(fy, "/checks"), headers=auth_headers).json()["cash_cutoff_locked"] is True
    r = client.post(url, headers=auth_headers)
    assert r.status_code == 400 and "rättad momsdeklaration" in r.json()["detail"]
    r = client.post(url, json={"after_declaration": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    # January is declared too, so the payment is corrected in February
    assert [v["transaction_date"] for v in r.json()["booked"]] == ["2025-12-31", "2026-02-01"]
    assert _balances(db_session, company, 2025)[2611] == before[2611] - 2500
    after = _balances(db_session, company, 2026)
    assert after[3001] == 0 and after[2611] == 0 and after[1510] == -12500  # 12 500 comes with the opening balance


def test_a_reversed_cutoff_makes_the_invoice_unbooked_again(client, auth_headers, db_session, ef):  # noqa: F811
    company, fy, inv = _cash_year(client, auth_headers, db_session, ef, pay=True)
    before = _balances(db_session, company, 2025), _balances(db_session, company, 2026)
    url = _url(fy, "/cash-method-cutoff")
    first, correction = client.post(url, headers=auth_headers).json()["booked"]
    r = _reverse(client, auth_headers, correction["id"])
    assert r.status_code == 400 and "fakturans" in r.json()["detail"]
    assert _reverse(client, auth_headers, first["id"], "2026-02-01").status_code == 400
    r = _reverse(client, auth_headers, first["id"])
    assert r.status_code == 201 and r.json()["transaction_date"] == "2025-12-31"
    db_session.expire_all()
    assert db_session.get(Invoice, inv.id).invoice_verification_id is None
    after = _balances(db_session, company, 2025), _balances(db_session, company, 2026)
    for old, new in zip(before, after, strict=True):
        assert {n: v for n, v in new.items() if v} == {n: v for n, v in old.items() if v}
    # the reversal itself cannot be reversed, but the invoice can be booked again
    assert _reverse(client, auth_headers, r.json()["id"], "2025-12-31").status_code == 400
    assert len(client.post(url, headers=auth_headers).json()["booked"]) == 2
    assert _balances(db_session, company, 2026)[3001] == 0


def test_a_cutoff_paid_against_the_receivable_is_kept(client, auth_headers, db_session, ef):  # noqa: F811
    company, fy, inv = _cash_year(client, auth_headers, db_session, ef, pay=False)
    booked = client.post(_url(fy, "/cash-method-cutoff"), headers=auth_headers).json()["booked"]
    r = client.post(f"/api/invoices/{inv.id}/mark-paid", json={"paid_date": "2026-01-10"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    r = _reverse(client, auth_headers, booked[0]["id"])
    assert r.status_code == 400 and "kreditfaktura" in r.json()["detail"]


def test_ink2s_rows_add_up():
    tax = {
        "non_deductible": "100.90",
        "tax_free": "10.90",
        "schablon": "5.90",
        "uplift": "3.90",
        "previous_loss": "0",
        "taxable": "1202",
    }
    fields = declaration_service.ink2s(tax, D("1000.90"), D("100.90"))
    rows = fields["7650"] + fields["7651"] + fields["7653"] - fields["7754"] + fields["7654"] + fields["7673"]
    assert fields["7670"] == rows
    assert declaration_service.ink2(fields)["7104"] == rows


def test_ink2s_with_a_fund_above_the_limit(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    lines = [PostingLine(8811, debit=D("90000")), PostingLine(2125, credit=D("90000"))]
    _post(db_session, company, fy, date(2025, 12, 31), lines)
    db_session.commit()
    _prepare(client, auth_headers, fy)
    blocks = client.get(_url(fy, "/declaration"), headers=auth_headers).json()["blocks"]
    s = {f["code"]: f["amount"] for f in next(b for b in blocks if b["form"] == "INK2S")["fields"]}
    plus = sum(s.get(c, 0) for c in ("7650", "7651", "7653", "7654", "7673"))
    minus = sum(s.get(c, 0) for c in ("7750", "7754", "7763"))
    assert s["7670"] == plus - minus and abs(s["7670"] - 173549) <= 3


def test_every_result_account_has_a_row_in_ink2r():
    for number in range(3000, 8990):
        assert declaration_service._range_for(number, declaration_service.INK2R_INCOME), number
    fields = declaration_service.ink2r({8805: D("500")}, D("-500"))
    assert fields["7527"] == 500


def test_trial_balance_is_for_one_year(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    nxt, _ = fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    db_session.commit()
    params = {"company_id": company.id, "fiscal_year_id": fy.id}
    data = client.get("/api/reports/trial-balance", params=params, headers=auth_headers).json()
    numbers = [a["account_number"] for a in data["accounts"]]
    assert len(numbers) == len(set(numbers))
    bank = next(a for a in data["accounts"] if a["account_number"] == 1930)
    assert (bank["opening_balance"], bank["closing_balance"]) == (
        167433,
        float(_balances(db_session, company, 2025)[1930]),
    )
    assert data["balanced"] is True
