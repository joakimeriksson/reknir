"""Cases where the closing or the asset register booked wrong amounts, or got stuck."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.models.account import Account
from app.models.fiscal_year import FiscalYear
from app.models.fixed_asset import FixedAsset
from app.models.verification import Verification
from app.services import deadline_service, invoice_service, ledger_service
from app.services import fixed_asset_service as fas
from app.services.ledger_service import PeriodLockedError, PostingLine
from tests.routers.test_year_end_closing import (  # noqa: F401  (ab is a fixture)
    _balances,
    _complete,
    _next_year,
    _post,
    _prepare,
    _url,
    ab,
)

D = Decimal


def _account_id(db, fy, number):
    return db.query(Account).filter_by(fiscal_year_id=fy.id, account_number=number).one().id


def _adjust(client, headers, fy, debit, credit, amount="500"):
    body = {
        "kind": "other",
        "description": "Test",
        "debit_account": debit,
        "credit_account": credit,
        "amount": amount,
    }
    return client.post(_url(fy, "/adjustments"), json=body, headers=headers)


def _tax(client, headers, fy, **choice):
    if choice:
        assert client.patch(_url(fy), json=choice, headers=headers).status_code == 200
    return client.get(_url(fy, "/tax"), headers=headers).json()


def _reverse(client, headers, verification_id, day):
    r = client.post(f"/api/verifications/{verification_id}/reverse", json={"transaction_date": day}, headers=headers)
    assert r.status_code == 201, r.text


def test_adjustments_cannot_touch_vat_or_income_tax(client, auth_headers, db_session, ab):  # noqa: F811
    _, fy = ab
    _prepare(client, auth_headers, fy)
    for debit, credit, word in [(2640, 6110, "momskonto"), (6110, 2611, "momskonto"), (8910, 2512, "skattekonto")]:
        r = _adjust(client, auth_headers, fy, debit, credit)
        assert r.status_code == 400 and word in r.json()["detail"], r.text


def test_fund_booked_by_hand_is_deducted_whatever_is_chosen(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _post(
        db_session,
        company,
        fy,
        date(2025, 12, 31),
        [PostingLine(8811, debit=D("50000")), PostingLine(2125, credit=D("50000"))],
    )
    db_session.commit()
    _prepare(client, auth_headers, fy)
    data = _tax(client, auth_headers, fy, pfond_choice="none")
    assert data["tax"]["allocation"] == 50000 and data["tax"]["taxable"] == 231398 - 50000
    data = _tax(client, auth_headers, fy, pfond_choice="max")
    assert data["tax"]["allocation"] == 57849 and data["tax"]["tax"] == 35749
    _complete(client, auth_headers, fy)
    assert _balances(db_session, company, 2025)[2125] == -57849


def test_fund_booked_by_hand_above_the_limit(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    _post(
        db_session,
        company,
        fy,
        date(2025, 12, 31),
        [PostingLine(8811, debit=D("90000")), PostingLine(2125, credit=D("90000"))],
    )
    db_session.commit()
    _prepare(client, auth_headers, fy)
    tax = _tax(client, auth_headers, fy, pfond_choice="none")["tax"]
    assert tax["allocation"] == 57849 and tax["taxable"] == 173549
    notes = client.get(_url(fy, "/plan"), headers=auth_headers).json()["notes"]
    assert any("högsta tillåtna" in note for note in notes)


def _taken_over(**kw):
    values = {
        "name": "Maskin",
        "acquisition_date": date(2024, 1, 1),
        "acquisition_cost": D("60000"),
        "residual_value": D("0"),
        "useful_life_months": 60,
        "opening_accumulated_depreciation": D("30000"),
        "opening_accumulated_as_of": date(2025, 12, 31),
        **kw,
    }
    asset = FixedAsset(**values)
    fas.apply_category(asset, "inventarier")
    return asset


def test_asset_taken_over_ahead_of_the_linear_plan():
    asset = _taken_over()
    assert fas.accumulated_at(asset, date(2025, 12, 31)) == 30000
    # already booked in the other program
    assert fas.planned_for_period(asset, date(2025, 1, 1), date(2025, 12, 31)) == 0
    years = [fas.planned_for_period(asset, date(y, 1, 1), date(y, 12, 31)) for y in (2026, 2027, 2028, 2029)]
    assert years == [12000, 12000, 6000, 0]


def test_asset_taken_over_during_the_year():
    asset = _taken_over(opening_accumulated_depreciation=D("18000"), opening_accumulated_as_of=date(2025, 6, 30))
    assert fas.planned_for_period(asset, date(2025, 1, 1), date(2025, 12, 31)) == 6000  # July-December
    assert fas.planned_for_period(asset, date(2026, 1, 1), date(2026, 12, 31)) == 12000


def test_disposal_needs_the_earlier_depreciation_in_the_ledger(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    asset = _taken_over(
        company_id=company.id,
        acquisition_date=date(2022, 1, 1),
        opening_accumulated_depreciation=D("0"),
        opening_accumulated_as_of=None,
    )
    db_session.add(asset)
    db_session.commit()
    # planned 36 000 kr through 2024, but 1229 holds 18 133
    r = client.post(f"/api/fixed-assets/{asset.id}/dispose", json={"disposed_date": "2025-03-01"}, headers=auth_headers)
    assert r.status_code == 400 and "1229" in r.json()["detail"]
    db_session.expire_all()
    assert asset.disposed_date is None


def test_reversing_a_disposal_brings_the_asset_back(client, auth_headers, db_session, ab):  # noqa: F811
    company, fy = ab
    asset = db_session.query(FixedAsset).filter_by(name="Bärbar dator").one()
    before = fas.year_figures(asset, fy)
    url = f"/api/fixed-assets/{asset.id}/dispose"
    r = client.post(url, json={"disposed_date": "2025-07-15", "sale_amount": "1000"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    db_session.expire_all()
    _reverse(client, auth_headers, asset.disposal_verification_id, "2025-07-16")
    db_session.expire_all()
    assert (asset.disposed_date, asset.disposal_amount, asset.disposal_verification_id) == (None, None, None)
    assert fas.year_figures(asset, fy) == before
    r = client.post(url, json={"disposed_date": "2025-08-15", "sale_amount": "2000"}, headers=auth_headers)
    assert r.status_code == 200, r.text


def test_reversed_appropriation_can_be_booked_again(
    client,
    auth_headers,
    admin_auth_headers,
    db_session,
    ab,  # noqa: F811
):
    company, fy = ab
    _prepare(client, auth_headers, fy)
    _complete(client, auth_headers, fy)
    r = client.post(
        _url(fy, "/appropriation"), json={"meeting_date": "2026-05-20", "dividend": "60000"}, headers=auth_headers
    )
    _reverse(client, auth_headers, r.json()["overview"]["appropriation_verification_id"], "2026-05-21")
    overview = client.get(_url(fy), headers=auth_headers).json()
    assert overview["appropriation_verification_id"] is None and overview["can_reopen"] is True
    r = client.post(
        _url(fy, "/appropriation"), json={"meeting_date": "2026-05-22", "dividend": "50000"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    balances = _balances(db_session, company, 2026)
    assert balances[2098] == 0 and balances[2898] == -50000


@pytest.mark.parametrize("how", ["elsewhere", "by_hand"])
def test_a_closed_year_takes_no_entries(client, auth_headers, db_session, ab, how):  # noqa: F811
    company, fy = ab
    if how == "elsewhere":
        r = client.post(f"/api/fiscal-years/{fy.id}/mark-closed", json={}, headers=auth_headers)
    else:
        r = client.patch(f"/api/fiscal-years/{fy.id}", json={"is_closed": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    db_session.expire_all()
    invoice = SimpleNamespace(company_id=company.id, invoice_date=date(2025, 12, 15))
    with pytest.raises(PeriodLockedError):
        invoice_service.create_supplier_invoice_verification(db_session, invoice)
    with pytest.raises(PeriodLockedError):
        invoice_service.create_invoice_payment_verification(db_session, invoice, date(2025, 12, 15), D("1"))
    ledger_service.assert_period_open(db_session, company.id, date(2026, 1, 1))
    # its return and annual report are not followed up in Reknir
    statuses = {d.status for d in deadline_service.annual_deadlines(db_session, company, fy, today=date(2026, 12, 1))}
    assert statuses == {"locked"}


def test_year_closed_elsewhere_stays_closed_while_the_next_year_is(
    client,
    auth_headers,
    admin_auth_headers,
    db_session,
    ab,  # noqa: F811
):
    company, fy = ab
    nxt = _next_year(db_session, company)
    assert client.post(f"/api/fiscal-years/{fy.id}/mark-closed", json={}, headers=auth_headers).status_code == 200
    nxt = db_session.get(FiscalYear, nxt.id)
    nxt.is_closed = True
    db_session.commit()
    assert client.get(_url(fy), headers=auth_headers).json()["can_reopen"] is False
    r = client.post(_url(fy, "/reopen"), json={"reason": "Fel"}, headers=admin_auth_headers)
    assert r.status_code == 400 and "2026" in r.json()["detail"]
    nxt.is_closed = False
    db_session.commit()
    r = client.post(_url(fy, "/reopen"), json={"reason": "Fel"}, headers=admin_auth_headers)
    assert r.status_code == 200, r.text


def test_year_closed_before_reknir_had_closing_can_be_reopened(
    client,
    auth_headers,
    admin_auth_headers,
    db_session,
    ab,  # noqa: F811
):
    company, fy = ab
    # closed, but with no closing on record
    fy.is_closed = True
    db_session.commit()
    before = db_session.query(Verification).filter_by(company_id=company.id).count()
    overview = client.get(_url(fy), headers=auth_headers).json()
    assert overview["status"] == "closed_elsewhere" and overview["can_reopen"] is True

    assert client.post(_url(fy, "/reopen"), json={"reason": "Fel"}, headers=auth_headers).status_code == 403
    r = client.post(_url(fy, "/reopen"), json={"reason": " "}, headers=admin_auth_headers)
    assert r.status_code == 400
    assert client.get(_url(fy), headers=auth_headers).json()["status"] == "closed_elsewhere"

    r = client.post(_url(fy, "/reopen"), json={"reason": "Resultatet var inte bokfört"}, headers=admin_auth_headers)
    assert r.status_code == 200, r.text
    opened = r.json()["overview"]
    assert opened["status"] == "in_progress" and opened["fiscal_year"]["is_closed"] is False
    assert [e["reason"] for e in opened["events"]] == ["Resultatet var inte bokfört"]
    assert db_session.query(Verification).filter_by(company_id=company.id).count() == before

    # the books are locked past the year: a correction needs the lock moved back
    locks = f"/api/companies/{company.id}/period-locks"
    assert client.post(locks, json={"locked_through": "2026-09-30"}, headers=auth_headers).status_code == 201
    entry = {
        "company_id": company.id,
        "fiscal_year_id": fy.id,
        "series": "A",
        "transaction_date": "2025-12-31",
        "description": "Rättelse",
        "transaction_lines": [
            {"account_id": _account_id(db_session, fy, 6110), "debit": "100", "credit": "0"},
            {"account_id": _account_id(db_session, fy, 1930), "debit": "0", "credit": "100"},
        ],
    }
    assert client.post("/api/verifications/", json=entry, headers=auth_headers).status_code == 403
    r = client.post(
        f"{locks}/move-back", json={"locked_through": "2024-12-31", "reason": "Rätta 2025"}, headers=admin_auth_headers
    )
    assert r.status_code == 201, r.text
    assert client.post("/api/verifications/", json=entry, headers=auth_headers).status_code == 201

    _prepare(client, auth_headers, fy, bank="401233")
    _complete(client, auth_headers, fy)
    assert client.get(_url(fy), headers=auth_headers).json()["status"] == "completed"
    assert client.get(locks, headers=auth_headers).json()["locked_through"] == "2025-12-31"


def test_year_that_was_never_closed_cannot_be_reopened(client, admin_auth_headers, ab):  # noqa: F811
    _, fy = ab
    r = client.post(_url(fy, "/reopen"), json={"reason": "Fel"}, headers=admin_auth_headers)
    assert r.status_code == 404
