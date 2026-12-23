"""Payments across years, rounding, missing years and entries that belong to a closing."""

from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.company import AccountingBasis
from app.models.fiscal_year import FiscalYear
from app.models.invoice import InvoiceLine
from app.models.verification import TransactionLine, Verification
from app.models.year_end_closing import YearEndClosing
from app.services import fiscal_year_service, invoice_service
from app.services import year_end_closing_service as svc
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


def _sum(verification):
    return sum((line.debit - line.credit for line in verification.transaction_lines), D("0"))


def test_payment_next_year_does_not_touch_the_old_year(client, auth_headers, db_session, ef):  # noqa: F811
    """The invoice line has an account chosen, which belongs to the invoice's year."""
    company, fy = ef
    inv = _customer_invoice(db_session, company, fy, date(2025, 12, 12), "10000", "2500")
    sales = db_session.query(Account).filter_by(fiscal_year_id=fy.id, account_number=3001).one()
    db_session.query(InvoiceLine).filter_by(invoice_id=inv.id).one().account_id = sales.id
    db_session.commit()
    fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    db_session.commit()
    before = _balances(db_session, company, 2025)
    r = client.post(f"/api/invoices/{inv.id}/mark-paid", json={"paid_date": "2026-01-10"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _balances(db_session, company, 2025) == before
    assert _balances(db_session, company, 2026)[3001] == -10000

    client.post(_url(fy, "/start"), headers=auth_headers)
    r = client.post(_url(fy, "/cash-method-cutoff"), headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _balances(db_session, company, 2025)[3001] == before[3001] - 10000
    after = _balances(db_session, company, 2026)
    assert after[3001] == 0 and after[2611] == 0


def test_part_payment_balances_to_the_ore(db_session, ef):  # noqa: F811
    company, fy = ef
    inv = _customer_invoice(db_session, company, fy, date(2025, 11, 1), "100", "25")
    db_session.add(
        InvoiceLine(
            invoice_id=inv.id,
            description="Rad 2",
            quantity=1,
            unit_price=D("100"),
            vat_rate=D("25"),
            net_amount=D("100"),
            vat_amount=D("25"),
            total_amount=D("125"),
        )
    )
    inv.total_amount, inv.net_amount, inv.vat_amount = D("250"), D("200"), D("50")
    db_session.commit()
    before = _balances(db_session, company, 2025)
    v = invoice_service.create_invoice_payment_verification(
        db_session, inv, date(2025, 11, 5), D("100.01"), accounting_basis=AccountingBasis.CASH
    )
    db_session.expire_all()
    assert _sum(v) == 0
    after = _balances(db_session, company, 2025)
    assert after[1930] - before[1930] == D("100.01")
    # the stored balance follows the lines
    for a in db_session.query(Account).filter_by(fiscal_year_id=fy.id):
        assert a.current_balance == after[a.account_number], a.account_number


def test_invoice_with_rounded_lines_balances(db_session, ef):  # noqa: F811
    company, fy = ef
    inv = _customer_invoice(db_session, company, fy, date(2025, 11, 1), "50", "12.50")
    inv.total_amount = D("62.49")
    db_session.commit()
    assert _sum(invoice_service.create_invoice_verification(db_session, inv)) == 0


@pytest.mark.parametrize("off,severity", [("0.01", "warning"), ("5", "blocking")])
def test_unbalanced_verifications(client, auth_headers, db_session, ab, off, severity):  # noqa: F811
    company, fy = ab
    v = _post(
        db_session,
        company,
        fy,
        date(2025, 7, 1),
        [PostingLine(6110, debit=D("100")), PostingLine(1930, credit=D("100"))],
    )
    db_session.query(TransactionLine).filter_by(verification_id=v.id).filter(
        TransactionLine.debit > 0
    ).one().debit += D(off)
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    assert _checks(client, auth_headers, fy)["unbalanced"]["severity"] == severity


def test_missing_year_in_between_is_created(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _next_year(db_session, company, 2027)
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    db_session.expire_all()
    years = db_session.query(FiscalYear).filter_by(company_id=company.id).order_by(FiscalYear.start_date).all()
    assert [(y.start_date.year, y.end_date) for y in years][1] == (2026, date(2026, 12, 31))
    assert _balances(db_session, company, 2026)[2098] == -133130
    assert _balances(db_session, company, 2027) == {}


def test_next_year_without_accounts_gets_the_whole_chart(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _next_year(db_session, company)
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    assert {3001, 5010, 6110, 1930} <= set(_balances(db_session, company, 2026))


def test_opening_balances_are_not_taken_from_an_incomplete_year(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    previous = FiscalYear(
        company_id=company.id, year=2024, label="2024", start_date=date(2024, 1, 1), end_date=date(2024, 12, 31)
    )
    db_session.add(previous)
    db_session.commit()
    before = _balances(db_session, company, 2025)
    url = f"/api/fiscal-years/{fy.id}/carry-opening-balances"
    r = client.post(url, headers=auth_headers)
    assert r.status_code == 400 and "inga konton" in r.json()["detail"]
    # a profit that was never booked on 2099
    _account(db_session, company, previous, 1930, "Företagskonto", "100000")
    previous.is_closed = True
    db_session.commit()
    r = client.post(url, headers=auth_headers)
    assert r.status_code == 400 and "8999" in r.json()["detail"]
    assert _balances(db_session, company, 2025) == before
    client.post(_url(fy, "/start"), headers=auth_headers)
    check = _checks(client, auth_headers, fy)["opening_balances"]
    assert check["severity"] == "blocking" and check["action"] is None


def test_what_a_completed_closing_rests_on_is_kept(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    closing = db_session.query(YearEndClosing).one()
    entry = closing.get_list("verification_ids")[-1]
    r = client.post(
        f"/api/verifications/{entry}/reverse", json={"transaction_date": "2026-02-01"}, headers=auth_headers
    )
    assert r.status_code == 400 and "bokslutet" in r.json()["detail"]
    db_session.expire_all()
    assert db_session.get(Verification, entry).reversed_by_verification_id is None

    r = client.patch(f"/api/companies/{company.id}", json={"company_form": "sole_trader"}, headers=auth_headers)
    assert r.status_code == 400 and "2025" in r.json()["detail"]
    r = client.patch(f"/api/companies/{company.id}", json={"name": "Nytt namn AB"}, headers=auth_headers)
    assert r.status_code == 200, r.text


def test_a_second_request_sees_that_the_closing_is_done(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    count = db_session.query(Verification).count()
    fy = db_session.get(FiscalYear, fy.id)
    with pytest.raises(svc.ClosingError, match="slutfört"):
        svc.complete(db_session, company, fy, svc.get_closing(db_session, fy), None)
    assert db_session.query(Verification).count() == count
