"""Year-end closing end to end.

The aktiebolag case uses the mockup's figures: result before closing 252 400,
depreciation 18 158, accruals −7 514, periodiseringsfond 57 849, tax 35 749
and the year's result 133 130, through to the INK2 fields and the SRU files.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.company import AccountingBasis, CompanyForm
from app.models.compliance import PeriodLock
from app.models.fiscal_year import FiscalYear
from app.models.fixed_asset import FixedAsset, FixedAssetDepreciation
from app.models.verification import Verification
from app.models.year_end_closing import YearEndClosing
from app.services import deadline_service, declaration_service, fixed_asset_service, ledger_service, sru_service
from app.services import year_end_closing_service as svc
from app.services.ledger_service import PostingLine

D = Decimal


def _account(db, company, fy, number, name, ib="0"):
    a = Account(
        company_id=company.id,
        fiscal_year_id=fy.id,
        account_number=number,
        name=name,
        account_type=svc.account_service.account_type_for_number(number),
        opening_balance=D(ib),
        current_balance=D(ib),
    )
    db.add(a)
    return a


def _post(db, company, fy, when, lines, series="A", text="test"):
    return ledger_service.post_verification(
        db, company_id=company.id, fiscal_year=fy, series=series, transaction_date=when, description=text, lines=lines
    )


@pytest.fixture
def ab(db_session, test_company_with_fiscal_year):
    """Exempel AB, fiscal year 2025, books as in the mockup."""
    company, fy = test_company_with_fiscal_year
    company.org_number = "559123-4567"
    company.company_form = CompanyForm.LIMITED_COMPANY
    company.is_vat_registered = True
    for number, name, ib in [
        (1220, "Inventarier och verktyg", "80000"),
        (1229, "Ackumulerade avskrivningar på inventarier och verktyg", "-18133"),
        (1510, "Kundfordringar", "0"),
        (1930, "Företagskonto", "167433"),
        (2081, "Aktiekapital", "-25000"),
        (2091, "Balanserad vinst eller förlust", "-129300"),
        (2123, "Periodiseringsfond 2023", "-30000"),
        (2124, "Periodiseringsfond 2024", "-45000"),
        (2440, "Leverantörsskulder", "0"),
        (2611, "Utgående moms 25 %", "0"),
        (2640, "Ingående moms", "0"),
        (3001, "Försäljning", "0"),
        (5010, "Lokalhyra", "0"),
        (6072, "Representation, ej avdragsgill", "0"),
        (6110, "Kontorsmaterial", "0"),
        (6530, "Redovisningstjänster", "0"),
    ]:
        _account(db_session, company, fy, number, name, ib)
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 3, 31),
        [PostingLine(1930, debit=D("500000")), PostingLine(3001, credit=D("500000"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 4, 1),
        [PostingLine(5010, debit=D("120000")), PostingLine(1930, credit=D("120000"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 5, 1),
        [PostingLine(6072, debit=D("3200")), PostingLine(1930, credit=D("3200"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 5, 2),
        [PostingLine(6110, debit=D("124400")), PostingLine(1930, credit=D("124400"))],
    )
    printer = _post(
        db_session,
        company,
        fy,
        date(2025, 6, 10),
        [PostingLine(1220, debit=D("18500")), PostingLine(1930, credit=D("18500"))],
    )
    for name, acquired, cost, purchase in [
        ("Bärbar dator", date(2024, 3, 15), "32000", None),
        ("Kontorsmöbler", date(2023, 9, 1), "48000", None),
        ("Skrivare", date(2025, 6, 10), "18500", printer.id),
    ]:
        asset = FixedAsset(
            company_id=company.id,
            name=name,
            acquisition_date=acquired,
            acquisition_cost=D(cost),
            residual_value=D("0"),
            useful_life_months=60,
            opening_accumulated_depreciation=D("0"),
            purchase_verification_id=purchase,
        )
        fixed_asset_service.apply_category(asset, "inventarier")
        db_session.add(asset)
    db_session.commit()
    return company, fy


def _url(fy, path=""):
    return f"/api/fiscal-years/{fy.id}/closing{path}"


def _prepare(client, headers, fy, bank="401333"):
    """Start, reconcile the bank, go through the checklist, add the mockup's accruals."""
    assert client.post(_url(fy, "/start"), headers=headers).status_code == 200
    r = client.put(_url(fy, "/reconciliations/1930"), json={"statement_balance": bank}, headers=headers)
    assert r.status_code == 200, r.text
    for key, *_ in svc.CHECKLIST:
        status = "not_applicable" if key == "inventory_counted" else "done"
        assert client.put(_url(fy, f"/checklist/{key}"), json={"status": status}, headers=headers).status_code == 200
    for body in [
        {
            "kind": "prepaid_expense",
            "description": "Förutbetald hyra januari 2026",
            "debit_account": 1710,
            "credit_account": 5010,
            "amount": "15000",
        },
        {
            "kind": "accrued_expense",
            "description": "Upplupet bokslutsarvode",
            "debit_account": 6530,
            "credit_account": 2990,
            "amount": "12000",
        },
        {
            "kind": "vacation_pay",
            "description": "Semesterlöneskuld",
            "debit_account": 7090,
            "credit_account": 2920,
            "amount": "8000",
        },
    ]:
        r = client.post(_url(fy, "/adjustments"), json=body, headers=headers)
        assert r.status_code == 201, r.text
    return r.json()


def test_ab_closing_from_checks_to_sru_files(client, auth_headers, db_session, ab):
    company, fy = ab
    adjustments = _prepare(client, auth_headers, fy)
    assert adjustments["result"] == {
        "before_closing": 252400,
        "depreciation": -18158,
        "adjustments": -7514,
        "after_adjustments": 226728,
    }
    assert adjustments["depreciation"]["total"] == 18158
    vacation = next(a for a in adjustments["adjustments"] if a["kind"] == "vacation_pay")
    assert vacation["result_effect"] == -10514  # 8 000 + 31,42 % sociala avgifter
    assert vacation["reverse_next_year"] is False
    # names for the dialog, also for accounts the chart does not have yet
    assert adjustments["account_names"]["1710"] == "Förutbetalda hyreskostnader"
    assert adjustments["account_names"]["2960"] == "Upplupna räntekostnader"

    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    assert checks["counts"]["blocking"] == 0, [c for c in checks["checks"] if c["severity"] == "blocking"]
    assert checks["counts"]["warning"] == 0, [c for c in checks["checks"] if c["severity"] == "warning"]
    assert [r["status"] for r in checks["reconciliations"]] == ["ok"]

    tax = client.get(_url(fy, "/tax"), headers=auth_headers).json()
    t = tax["tax"]
    assert t["non_deductible"] == 3200 and t["schablon"] == 1470 and t["funds_at_start"] == 75000
    assert t["taxable_before_allocation"] == 231398
    assert t["max_allocation"] == 57849 and t["allocation"] == 57849
    assert t["taxable"] == 173549 and t["tax_base"] == 173540 and t["tax"] == 35749
    assert tax["final_result"] == 133130
    assert tax["control_balance"]["needed"] is False
    assert [(f["account_number"], f["reverse_by_year"], f["mandatory"]) for f in tax["funds"]] == [
        (2123, 2029, False),
        (2124, 2030, False),
    ]

    plan = client.get(_url(fy, "/plan"), headers=auth_headers).json()
    assert [(e["label"], e["amount"]) for e in plan["closing_entries"]] == [
        ("B1", 18158),
        ("B2", 15000),
        ("B3", 12000),
        ("B4", 10514),
        ("B5", 57849),
        ("B6", 35749),
        ("B7", 133130),
    ]
    assert plan["total"] == 282400 and plan["result_accounts_closed"] is True
    assert [(e["description"], e["amount"]) for e in plan["next_year_entries"]] == [
        ("Återföring: Förutbetald hyra januari 2026", 15000),
        ("Återföring: Upplupet bokslutsarvode", 12000),
        ("Årets resultat 2025 förs till vinst eller förlust från föregående år", 133130),
    ]

    summary = client.get(_url(fy, "/summary"), headers=auth_headers).json()
    assert summary["can_complete"] is True and summary["checklist"] == {"done": 8, "total": 8}

    assert client.post(_url(fy, "/complete"), json={"confirm": False}, headers=auth_headers).status_code == 400
    r = client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["next_fiscal_year_created"] is True
    assert result["overview"]["status"] == "completed"

    db_session.expire_all()
    fy = db_session.get(FiscalYear, fy.id)
    assert fy.is_closed
    assert ledger_service.locked_through(db_session, company.id) == date(2025, 12, 31)
    numbers = [
        v.verification_number
        for v in db_session.query(Verification)
        .filter_by(fiscal_year_id=fy.id, series="B")
        .order_by(Verification.verification_number)
    ]
    assert numbers == [1, 2, 3, 4, 5, 6, 7]
    assert db_session.query(FixedAssetDepreciation).count() == 3

    # the next year: opening balances, accruals reversed, the result moved to 2098
    nxt = db_session.query(FiscalYear).filter_by(company_id=company.id, year=2026).one()
    acc = {a.account_number: a for a in db_session.query(Account).filter_by(fiscal_year_id=nxt.id)}
    assert acc[2099].opening_balance == D("-133130") and acc[2099].current_balance == 0
    assert acc[2098].current_balance == D("-133130")
    assert acc[1710].opening_balance == D("15000") and acc[1710].current_balance == 0
    assert acc[5010].current_balance == D("15000")  # January's rent is a cost of 2026
    assert acc[2125].opening_balance == D("-57849")

    # reports
    params = {"company_id": company.id, "fiscal_year_id": fy.id}
    income = client.get("/api/reports/income-statement", params=params, headers=auth_headers).json()
    assert income["profit_loss"] == 133130
    balance = client.get("/api/reports/balance-sheet", params=params, headers=auth_headers).json()
    assert balance["balanced"] and balance["result_booked_to_equity"] == 133130

    # the tax return
    booked_tax = client.get(_url(fy, "/tax"), headers=auth_headers).json()
    assert booked_tax["booked"] is True and booked_tax["final_result"] == 133130
    assert booked_tax["tax"]["tax"] == 35749 and booked_tax["tax"]["allocation"] == 57849

    decl = client.get(_url(fy, "/declaration"), headers=auth_headers).json()
    assert decl["form"] == "INK2" and decl["preliminary"] is False
    fields = {(b["form"], f["code"]): f["amount"] for b in decl["blocks"] for f in b["fields"]}
    assert fields[("INK2", "7104")] == 173549
    assert {code: fields[("INK2S", code)] for code in ("7650", "7651", "7653", "7654", "7670")} == {
        "7650": 133130,
        "7651": 35749,
        "7653": 3200,
        "7654": 1470,
        "7670": 173549,
    }
    ink2r = {code: amount for (form, code), amount in fields.items() if form == "INK2R"}
    assert ink2r == {
        "7215": 62209,
        "7263": 15000,
        "7281": 401333,
        "7301": 25000,
        "7302": 262430,
        "7321": 132849,
        "7368": 35749,
        "7370": 22514,
        "7410": 500000,
        "7513": 244600,
        "7514": 10514,
        "7515": 18158,
        "7525": 57849,
        "7528": 35749,
        "7450": 133130,
    }

    info = client.get(_url(fy, "/declaration/sru/info"), headers=auth_headers)
    assert info.status_code == 200
    text = info.content.decode("iso-8859-1")
    assert "#ORGNR 165591234567" in text and "#POSTNR 12345" in text and "#FILNAMN BLANKETTER.SRU" in text
    blanketter = client.get(_url(fy, "/declaration/sru/blanketter"), headers=auth_headers).content.decode("iso-8859-1")
    lines = blanketter.splitlines()
    assert lines[0] == "#BLANKETT INK2-2025P4"
    assert "#UPPGIFT 7104 173549" in lines
    assert "#BLANKETT INK2R-2025P4" in lines and "#BLANKETT INK2S-2025P4" in lines
    assert "#UPPGIFT 7513 244600" in lines and lines[-1] == "#FIL_SLUT"
    assert not any(" 0" == line[-2:] and line.startswith("#UPPGIFT") for line in lines)

    # the year's verifications cannot be added to any more
    body = {
        "company_id": company.id,
        "fiscal_year_id": fy.id,
        "series": "A",
        "transaction_date": "2025-12-30",
        "description": "för sent",
        "transaction_lines": [
            {"account_id": acc[1930].id, "debit": "1", "credit": "0"},
            {"account_id": acc[3001].id, "debit": "0", "credit": "1"},
        ],
    }
    assert client.post("/api/verifications/", json=body, headers=auth_headers).status_code == 403
    assert (
        client.patch(f"/api/fiscal-years/{fy.id}", json={"is_closed": False}, headers=auth_headers).status_code == 400
    )
    assert client.delete(f"/api/fiscal-years/{fy.id}", headers=auth_headers).status_code == 400


def test_reopen_reverses_everything_and_the_closing_can_be_redone(
    client, auth_headers, admin_auth_headers, db_session, ab
):
    company, fy = ab
    _prepare(client, auth_headers, fy)
    assert client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers).status_code == 200

    # only an admin, and only with a reason
    assert client.post(_url(fy, "/reopen"), json={"reason": "Fel"}, headers=auth_headers).status_code == 403
    r = client.post(_url(fy, "/reopen"), json={"reason": "Glömd leverantörsfaktura"}, headers=admin_auth_headers)
    assert r.status_code == 200, r.text
    assert len(r.json()["reversals"]) == 10  # 7 closing entries + 3 on the first day of 2026

    db_session.expire_all()
    fy = db_session.get(FiscalYear, fy.id)
    assert not fy.is_closed
    assert db_session.query(FixedAssetDepreciation).count() == 0
    assert db_session.query(PeriodLock).count() == 0
    nxt = db_session.query(FiscalYear).filter_by(company_id=company.id, year=2026).one()
    acc = {a.account_number: a for a in db_session.query(Account).filter_by(fiscal_year_id=nxt.id)}
    assert acc[2099].opening_balance == 0 and acc[2098].current_balance == 0 and acc[5010].current_balance == 0
    events = [e["event"] for e in r.json()["overview"]["events"]]
    assert events[-1] == "reopened" and r.json()["overview"]["events"][-1]["reason"] == "Glömd leverantörsfaktura"

    # the closing can be completed again; B continues after the reversals
    r = client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    db_session.expire_all()
    acc = {a.account_number: a for a in db_session.query(Account).filter_by(fiscal_year_id=nxt.id)}
    assert acc[2098].current_balance == D("-133130")
    labels = sorted(
        v.verification_number for v in db_session.query(Verification).filter_by(fiscal_year_id=fy.id, series="B")
    )
    assert labels == list(range(1, 22))  # 7 + 7 reversals + 7 again

    # once the return is filed the year stays closed
    filed = client.put(_url(fy, "/filed"), json={"kind": "declaration", "filed_on": "2026-06-01"}, headers=auth_headers)
    assert filed.status_code == 200 and filed.json()["can_reopen"] is False
    blocked = client.post(_url(fy, "/reopen"), json={"reason": "x"}, headers=admin_auth_headers)
    assert blocked.status_code == 400 and "inlämnad" in blocked.json()["detail"]
    kinds = {
        d.kind: d.status for d in deadline_service.annual_deadlines(db_session, company, fy, today=date(2026, 6, 2))
    }
    assert kinds["ink2"] == "done" and kinds["annual_report"] == "open"


def test_profit_appropriation_after_the_annual_meeting(client, auth_headers, db_session, ab):
    company, fy = ab
    _prepare(client, auth_headers, fy)
    assert client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers).status_code == 200

    too_much = client.post(
        _url(fy, "/appropriation"), json={"meeting_date": "2026-05-20", "dividend": "300000"}, headers=auth_headers
    )
    assert too_much.status_code == 400 and "fria egna kapitalet" in too_much.json()["detail"]
    r = client.post(
        _url(fy, "/appropriation"), json={"meeting_date": "2026-05-20", "dividend": "50000"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    lines = {line["account_number"]: (line["debit"], line["credit"]) for line in r.json()["verification"]["lines"]}
    assert lines == {2098: (133130, 0), 2898: (0, 50000), 2091: (0, 83130)}
    assert r.json()["overview"]["can_reopen"] is False
    again = client.post(
        _url(fy, "/appropriation"), json={"meeting_date": "2026-05-21", "dividend": "0"}, headers=auth_headers
    )
    assert again.status_code == 400
    kinds = {
        d.kind: d.status for d in deadline_service.annual_deadlines(db_session, company, fy, today=date(2026, 5, 21))
    }
    assert kinds["annual_meeting"] == "done"


def test_completion_is_refused_until_the_checks_pass(client, auth_headers, db_session, ab):
    company, fy = ab
    client.post(_url(fy, "/start"), headers=auth_headers)
    r = client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers)
    assert r.status_code == 400 and "1930" in r.json()["detail"]  # the bank is not reconciled

    client.put(_url(fy, "/reconciliations/1930"), json={"statement_balance": "400000"}, headers=auth_headers)
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    differs = next(c for c in checks["checks"] if c["code"] == "bank_1930")
    assert differs["severity"] == "blocking" and "differens −1 333 kr" in differs["detail"]

    client.put(_url(fy, "/reconciliations/1930"), json={"statement_balance": "401333"}, headers=auth_headers)
    r = client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers)
    assert r.status_code == 400 and "checklistan" in r.json()["detail"]


def test_warnings_must_be_acknowledged(client, auth_headers, db_session, ab):
    company, fy = ab
    # a sale on 1510 without an invoice: the customer ledger no longer matches
    _post(
        db_session,
        company,
        fy,
        date(2025, 11, 1),
        [PostingLine(1510, debit=D("2500")), PostingLine(3001, credit=D("2500"))],
    )
    db_session.commit()
    _prepare(client, auth_headers, fy)
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    warning = next(c for c in checks["checks"] if c["code"] == "receivables")
    assert warning["severity"] == "warning" and warning["acknowledged"] is None
    r = client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers)
    assert r.status_code == 400 and "kvittera" in r.json()["detail"].lower()

    blank = client.post(_url(fy, "/acknowledgements"), json={"code": "receivables", "note": " "}, headers=auth_headers)
    assert blank.status_code == 400
    ack = client.post(
        _url(fy, "/acknowledgements"),
        json={"code": "receivables", "note": "Fakturan betalades i december och stängs i januari."},
        headers=auth_headers,
    )
    assert ack.status_code == 200, ack.text
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    assert checks["counts"]["warning"] == 0 and checks["counts"]["acknowledged"] == 1


def test_previous_year_must_be_closed_or_marked(client, auth_headers, admin_auth_headers, db_session, ab):
    company, fy = ab
    previous = FiscalYear(
        company_id=company.id, year=2024, label="2024", start_date=date(2024, 1, 1), end_date=date(2024, 12, 31)
    )
    db_session.add(previous)
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    check = next(c for c in checks["checks"] if c["code"] == "previous_year")
    assert check["severity"] == "blocking" and check["action"]["type"] == "mark_closed"

    r = client.post(
        f"/api/fiscal-years/{previous.id}/mark-closed", json={"note": "Bokslut gjort i Fortnox"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "closed_elsewhere"
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    assert next(c for c in checks["checks"] if c["code"] == "previous_year")["severity"] == "ok"
    # 2024 has no accounts, so the opening balances of 2025 do not match an empty year
    ib = next(c for c in checks["checks"] if c["code"] == "opening_balances")
    assert ib["severity"] == "blocking" and ib["action"]["type"] == "carry_opening_balances"

    # once the closing manages a year, its closed flag changes only through the closing
    r = client.patch(f"/api/fiscal-years/{previous.id}", json={"is_closed": False}, headers=auth_headers)
    assert r.status_code == 400 and "administratör" in r.json()["detail"]
    r = client.patch(f"/api/fiscal-years/{fy.id}", json={"is_closed": True}, headers=auth_headers)
    assert r.status_code == 400 and "påbörjat" in r.json()["detail"]
    r = client.post(_url(previous, "/reopen"), json={"reason": "Bokslutet görs i Reknir"}, headers=admin_auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["overview"]["status"] == "in_progress"
    assert r.json()["overview"]["fiscal_year"]["is_closed"] is False


def test_mandatory_fund_reversal_with_uplift(client, auth_headers, db_session, ab):
    company, fy = ab
    _account(db_session, company, fy, 2129, "Periodiseringsfond 2019", "-20000")
    bank = db_session.query(Account).filter_by(fiscal_year_id=fy.id, account_number=1930).one()
    bank.opening_balance += D("20000")
    bank.current_balance += D("20000")
    db_session.commit()
    _prepare(client, auth_headers, fy, bank="421333")
    tax = client.get(_url(fy, "/tax"), headers=auth_headers).json()
    fund = next(f for f in tax["funds"] if f["account_number"] == 2129)
    assert fund["year"] == 2019 and fund["mandatory"] and fund["reverse"]
    t = tax["tax"]
    assert t["fund_reversals"] == 20000 and t["uplift"] == 800  # funds from 2019 are reversed at 104 %
    assert t["schablon"] == 1862  # 1,96 % of 95 000
    plan = client.get(_url(fy, "/plan"), headers=auth_headers).json()
    reversal = next(e for e in plan["closing_entries"] if e["key"] == "fund_reversal:2129")
    assert {(line["account_number"], line["debit"], line["credit"]) for line in reversal["lines"]} == {
        (2129, 20000, 0),
        (8819, 0, 20000),
    }


def _save(client, headers, fy, expected=200, **body):
    r = client.patch(_url(fy), json=body, headers=headers)
    assert r.status_code == expected, r.text
    return r if expected != 200 else client.get(_url(fy, "/tax"), headers=headers).json()


def test_tax_adjustments_are_added_to_what_the_accounts_show(client, auth_headers, db_session, ab):
    company, fy = ab
    _account(db_session, company, fy, 8423, "Räntekostnader för skatter och avgifter")
    _account(db_session, company, fy, 8314, "Skattefria ränteintäkter")
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 9, 1),
        [PostingLine(8423, debit=D("700")), PostingLine(8314, credit=D("50")), PostingLine(1930, credit=D("650"))],
    )
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    t = client.get(_url(fy, "/tax"), headers=auth_headers).json()["tax"]
    assert [(a["account_number"], a["amount"], a["included"]) for a in t["non_deductible_accounts"]] == [
        (6072, 3200, True),
        (8423, 700, True),
    ]
    assert t["non_deductible"] == 3900 and t["tax_free"] == 50
    before = t["taxable_before_allocation"]

    # an amount of one's own comes on top, it does not replace the accounts
    t = _save(client, auth_headers, fy, non_deductible_extra=1000)["tax"]
    assert t["non_deductible"] == 4900 and t["non_deductible_extra"] == 1000
    assert t["taxable_before_allocation"] == before + 1000

    # an account that should not count can be left out
    t = _save(client, auth_headers, fy, excluded_tax_accounts=[6072])["tax"]
    assert t["non_deductible"] == 1700 and t["non_deductible_accounts"][0]["included"] is False
    t = _save(client, auth_headers, fy, excluded_tax_accounts=[], non_deductible_extra=None)["tax"]
    assert t["non_deductible"] == 3900


def test_pension_tax_is_booked_before_the_income_tax(client, auth_headers, db_session, ab, tmp_path):
    from app.services import archive_export_service as export_svc
    from app.services import archive_import_service as import_svc
    from tests.services.test_archive_roundtrip import _fresh_session

    company, fy = ab
    _account(db_session, company, fy, 7411, "Premier för kollektiva pensionsförsäkringar")
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 9, 1),
        [PostingLine(7411, debit=D("20000")), PostingLine(1930, credit=D("20000"))],
    )
    db_session.commit()
    _prepare(client, auth_headers, fy, bank="381333")
    tax = client.get(_url(fy, "/tax"), headers=auth_headers).json()
    t = tax["tax"]
    assert t["pension_tax"]["base"] == 20000 and t["pension_tax"]["to_book"] == 4852  # 24,26 %
    assert t["taxable_before_allocation"] == 231398 - 20000 - 4852
    entry = next(
        e
        for e in client.get(_url(fy, "/plan"), headers=auth_headers).json()["closing_entries"]
        if e["key"] == "pension_tax"
    )
    assert {(line["account_number"], line["debit"], line["credit"]) for line in entry["lines"]} == {
        (7533, 4852, 0),
        (2514, 0, 4852),
    }

    # the base can be corrected, and follows the company in the archive
    t = _save(client, auth_headers, fy, pension_base_override=30000)["tax"]
    assert t["pension_tax"]["to_book"] == 7278 and t["pension_tax"]["base_auto"] == 20000
    _save(client, auth_headers, fy, non_deductible_extra=10, excluded_tax_accounts=[6072])
    path = tmp_path / "a.zip"
    export_svc.export_archive(db_session, path, scope="company", company_ids=[company.id], uploads_dir=tmp_path)
    target = _fresh_session()
    import_svc.load_archive(target, import_svc.verify_archive(path), uploads_target=tmp_path / "u2", import_users=False)
    target.commit()
    imported = target.query(YearEndClosing).one()
    assert imported.pension_base_override == 30000 and imported.non_deductible_extra == 10
    assert imported.get_list("excluded_tax_accounts") == [6072]
    _save(client, auth_headers, fy, pension_base_override=None, non_deductible_extra=None, excluded_tax_accounts=[])

    r = client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    decl = client.get(_url(fy, "/declaration"), headers=auth_headers).json()
    fields = {(b["form"], f["code"]): f["amount"] for b in decl["blocks"] for f in b["fields"]}
    assert fields[("INK2", "7132")] == 20000  # punkt 1.4
    assert fields[("INK2R", "7514")] == 10514 + 20000 + 4852
    assert "#UPPGIFT 7132 20000" in client.get(
        _url(fy, "/declaration/sru/blanketter"), headers=auth_headers
    ).content.decode("iso-8859-1")


def test_pension_tax_already_booked_is_counted(client, auth_headers, db_session, ab):
    company, fy = ab
    _account(db_session, company, fy, 7411, "Pensionspremier")
    _account(db_session, company, fy, 7533, "Särskild löneskatt")
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 9, 1),
        [PostingLine(7411, debit=D("20000")), PostingLine(7533, debit=D("2000")), PostingLine(1930, credit=D("22000"))],
    )
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    pension = client.get(_url(fy, "/tax"), headers=auth_headers).json()["tax"]["pension_tax"]
    assert pension["tax"] == 4852 and pension["booked_before"] == 2000 and pension["to_book"] == 2852
    # within ten kronor it is rounding; more than the base gives is said, not booked back
    data = _save(client, auth_headers, fy, pension_base_override=8270)  # 2 006 kr
    assert data["tax"]["pension_tax"]["to_book"] == 0 and not data["notes"]
    data = _save(client, auth_headers, fy, pension_base_override=1000)
    assert data["tax"]["pension_tax"]["to_book"] == 0 and "högre än 24,26 %" in data["notes"][0]


def test_the_oldest_fund_is_returned_first(client, auth_headers, db_session, ab):
    company, fy = ab
    client.post(_url(fy, "/start"), headers=auth_headers)
    r = _save(client, auth_headers, fy, expected=400, voluntary_reversals=[2124])
    assert "äldsta" in r.json()["detail"]
    data = _save(client, auth_headers, fy, voluntary_reversals=[2123])
    assert [(f["account_number"], f["reverse"]) for f in data["funds"]] == [(2123, True), (2124, False)]
    data = _save(client, auth_headers, fy, voluntary_reversals=[2123, 2124])
    assert data["tax"]["fund_reversals"] == 75000 and data["tax"]["uplift"] == 0


def test_short_year_and_broken_year_funds(client, auth_headers, db_session, factory, test_user):
    """A six-month year gets half the schablonintäkt, and the uplift follows when the fund's year began."""
    company = factory.create_company(
        name="Brutet AB", org_number="559999-0002", user=test_user, company_form=CompanyForm.LIMITED_COMPANY
    )
    fy = FiscalYear(
        company_id=company.id, year=2026, label="2026", start_date=date(2026, 1, 1), end_date=date(2026, 6, 30)
    )
    db_session.add(fy)
    db_session.commit()
    for number, name, ib in [
        (1930, "Företagskonto", "500000"),
        (2081, "Aktiekapital", "-100000"),
        (2120, "Periodiseringsfond 2020", "-100000"),
        (2121, "Periodiseringsfond 2021", "-300000"),
    ]:
        _account(db_session, company, fy, number, name, ib)
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    data = _save(client, auth_headers, fy, voluntary_reversals=[2121])
    t = data["tax"]
    assert t["schablon"] == 5100 and t["schablon_months"] == 6  # 2,55 % of 400 000 for half a year
    # year end in June: the 2021 fund's year is taken to have begun 2020-07-01
    assert [(f["account_number"], f["uplift_rate"]) for f in data["funds"]] == [(2120, 0.04), (2121, 0.04)]
    assert t["uplift"] == 4000 + 12000
    assert any("Periodiseringsfond 2021" in note for note in data["notes"])

    # once that year is in Reknir its own start decides
    db_session.add(
        FiscalYear(
            company_id=company.id, year=2021, label="2021", start_date=date(2021, 1, 1), end_date=date(2021, 12, 31)
        )
    )
    db_session.commit()
    data = client.get(_url(fy, "/tax"), headers=auth_headers).json()
    assert data["tax"]["uplift"] == 4000 and not any("2021" in note for note in data["notes"])


def test_what_reknir_does_not_handle_is_said(client, auth_headers, db_session, ab):
    company, fy = ab
    _account(db_session, company, fy, 8210, "Utdelningar på andelar i andra företag")
    _account(db_session, company, fy, 1110, "Byggnader")
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 9, 1),
        [PostingLine(1110, debit=D("5000")), PostingLine(8210, credit=D("5000"))],
    )
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()["checks"]
    found = {c["code"]: c for c in checks if c["code"].startswith("unsupported_")}
    assert set(found) == {"unsupported_property", "unsupported_dividends"}
    assert all(c["severity"] == "warning" for c in found.values())
    assert found["unsupported_dividends"]["detail"].startswith("Konto 8210.")


def test_closing_cannot_be_completed_before_the_year_ends(client, auth_headers, db_session, factory, test_user):
    company = factory.create_company(
        name="Framtid AB", org_number="559999-0001", user=test_user, company_form=CompanyForm.LIMITED_COMPANY
    )
    future = factory.create_fiscal_year(company, year=date.today().year + 1)
    client.post(_url(future, "/start"), headers=auth_headers)
    checks = client.get(_url(future, "/checks"), headers=auth_headers).json()
    assert next(c for c in checks["checks"] if c["code"] == "year_ended")["severity"] == "blocking"


# ---------------------------------------------------------------------------
# enskild firma with the cash method
# ---------------------------------------------------------------------------


@pytest.fixture
def ef(db_session, factory, test_user):
    from app.services import default_account_service

    company = factory.create_company(
        name="Annas Snickeri",
        org_number="850312-1234",
        user=test_user,
        company_form=CompanyForm.SOLE_TRADER,
        accounting_basis=AccountingBasis.CASH,
        postal_code="12345",
        city="Uppsala",
    )
    fy = factory.create_fiscal_year(company, year=2025)
    for number, name, ib in [
        (1510, "Kundfordringar", "0"),
        (1930, "Företagskonto", "85000"),
        (2010, "Eget kapital", "-85000"),
        (2013, "Övriga egna uttag", "0"),
        (2018, "Övriga egna insättningar", "0"),
        (2440, "Leverantörsskulder", "0"),
        (2611, "Utgående moms 25 %", "0"),
        (2640, "Ingående moms", "0"),
        (3001, "Försäljning 25 %", "0"),
        (4000, "Inköp material", "0"),
        (6570, "Bankkostnader", "0"),
    ]:
        _account(db_session, company, fy, number, name, ib)
    db_session.commit()
    default_account_service.initialize_default_accounts_from_existing(db_session, company.id, fy.id)
    _post(
        db_session,
        company,
        fy,
        date(2025, 6, 1),
        [PostingLine(1930, debit=D("400000")), PostingLine(3001, credit=D("400000"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 6, 2),
        [PostingLine(4000, debit=D("87500")), PostingLine(1930, credit=D("87500"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 7, 1),
        [PostingLine(1930, debit=D("10000")), PostingLine(2018, credit=D("10000"))],
    )
    _post(
        db_session,
        company,
        fy,
        date(2025, 8, 1),
        [PostingLine(2013, debit=D("240000")), PostingLine(1930, credit=D("240000"))],
    )
    db_session.commit()
    return company, fy


def _customer_invoice(db, company, fy, when, net, vat):
    from app.models.customer import Customer
    from app.models.invoice import Invoice, InvoiceLine, InvoiceStatus

    customer = Customer(company_id=company.id, name="Kund")
    db.add(customer)
    db.flush()
    inv = Invoice(
        company_id=company.id,
        customer_id=customer.id,
        invoice_number=1001,
        invoice_date=when,
        due_date=when,
        total_amount=D(net) + D(vat),
        vat_amount=D(vat),
        net_amount=D(net),
        status=InvoiceStatus.ISSUED,
    )
    db.add(inv)
    db.flush()
    db.add(
        InvoiceLine(
            invoice_id=inv.id,
            description="Snickeri",
            quantity=1,
            unit_price=D(net),
            vat_rate=D("25"),
            net_amount=D(net),
            vat_amount=D(vat),
            total_amount=D(net) + D(vat),
        )
    )
    db.commit()
    return inv


def test_sole_trader_cash_method_closing(client, auth_headers, db_session, ef):
    company, fy = ef
    inv = _customer_invoice(db_session, company, fy, date(2025, 12, 12), "10000", "2500")
    # 2026 exists and the invoice is paid there before the closing is done
    from app.services import fiscal_year_service

    nxt, _ = fiscal_year_service.ensure_next_fiscal_year(db_session, fy)
    db_session.commit()
    paid = client.post(f"/api/invoices/{inv.id}/mark-paid", json={"paid_date": "2026-01-10"}, headers=auth_headers)
    assert paid.status_code == 200, paid.text

    client.post(_url(fy, "/start"), headers=auth_headers)
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    cutoff = next(c for c in checks["checks"] if c["code"] == "cash_cutoff")
    assert cutoff["severity"] == "blocking" and checks["cash_cutoff"][0]["open_amount"] == 12500

    r = client.post(_url(fy, "/cash-method-cutoff"), headers=auth_headers)
    assert r.status_code == 200, r.text
    booked = r.json()["booked"]
    assert booked[0]["label"] == "B1" and booked[0]["transaction_date"] == "2025-12-31"
    assert {(line["account_number"], line["debit"], line["credit"]) for line in booked[0]["lines"]} == {
        (1510, 12500, 0),
        (3001, 0, 10000),
        (2611, 0, 2500),
    }
    # the January payment was booked as income in 2026; now it clears the receivable
    correction = booked[1]
    assert correction["transaction_date"] == "2026-01-10"
    assert {(line["account_number"], line["debit"], line["credit"]) for line in correction["lines"]} == {
        (1510, 0, 12500),
        (3001, 10000, 0),
        (2611, 2500, 0),
    }
    db_session.expire_all()
    acc26 = {a.account_number: a for a in db_session.query(Account).filter_by(fiscal_year_id=nxt.id)}
    assert acc26[3001].current_balance == 0 and acc26[2611].current_balance == 0

    # the VAT for October-December is then declared: 2611 is moved to 2650
    db_session.expire_all()
    _post(
        db_session,
        company,
        db_session.get(FiscalYear, fy.id),
        date(2025, 12, 31),
        [PostingLine(2611, debit=D("2500")), PostingLine(2650, credit=D("2500"))],
        text="Momsredovisning Q4",
    )
    db_session.commit()

    client.put(_url(fy, "/reconciliations/1930"), json={"statement_balance": "167500"}, headers=auth_headers)
    for key, *_ in svc.CHECKLIST:
        client.put(_url(fy, f"/checklist/{key}"), json={"status": "done"}, headers=auth_headers)
    tax = client.get(_url(fy, "/tax"), headers=auth_headers).json()
    assert tax["final_result"] == 322500  # 400 000 + 10 000 − 87 500
    assert tax["tax"]["kind"] == "NE"
    ne = tax["tax"]["ne"]
    assert ne["R12"] == 322500 and ne["R34"] == 96750  # 30 % periodiseringsfond
    assert ne["R43"] == 56437  # 25 % of 225 750
    assert ne["R47"] == 169313
    assert {row["account_number"]: row["amount"] for row in tax["equity"]["rows"]} == {
        2010: 85000,
        2013: -240000,
        2018: 10000,
        2019: 322500,
    }
    assert tax["equity"]["total"] == 177500

    plan = client.get(_url(fy, "/plan"), headers=auth_headers).json()
    assert [e["key"] for e in plan["closing_entries"]] == ["result"]
    carry = plan["next_year_entries"][0]
    assert {(line["account_number"], line["debit"], line["credit"]) for line in carry["lines"]} == {
        (2013, 0, 240000),
        (2018, 10000, 0),
        (2019, 322500, 0),
        (2010, 0, 92500),
    }

    r = client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    db_session.expire_all()
    acc26 = {a.account_number: a for a in db_session.query(Account).filter_by(fiscal_year_id=nxt.id)}
    assert acc26[2010].current_balance == D("-177500")
    assert acc26[2019].current_balance == 0 and acc26[2013].current_balance == 0

    decl = client.get(_url(fy, "/declaration"), headers=auth_headers).json()
    assert decl["form"] == "NE"
    fields = {f["row"]: f["amount"] for f in decl["blocks"][0]["fields"]}
    assert fields["R1"] == 410000 and fields["R5"] == 87500 and fields["R11"] == 322500
    assert fields["B7"] == 12500 and fields["B9"] == 167500 and fields["B10"] == 177500
    # a förenklat årsbokslut (turnover below 3 million): the VAT debt is a tax debt
    assert fields["B14"] == 2500 and "B16" not in fields
    assert fields["R34"] == 96750 and fields["R47"] == 169313
    blanketter = client.get(_url(fy, "/declaration/sru/blanketter"), headers=auth_headers).content.decode("iso-8859-1")
    assert "#BLANKETT NE-2025P4" in blanketter
    assert "#IDENTITET 198503121234" in blanketter
    assert "#UPPGIFT 7023" not in blanketter
    assert "#UPPGIFT 7440 322500" in blanketter and "#UPPGIFT 7630 169313" in blanketter

    # next year's closing starts from this year's R43
    client.post(_url(nxt, "/start"), headers=auth_headers)
    tax26 = client.get(_url(nxt, "/tax"), headers=auth_headers).json()["tax"]
    assert tax26["ne"]["R40"] == 56437 and tax26["ne_from_previous_closing"] == "2025"
    assert not tax26["ne_overridden"]["R40"]

    # a later payment of a booked invoice clears the receivable (cash method)
    from app.models.invoice import Invoice

    inv = db_session.get(Invoice, inv.id)
    assert inv.invoice_verification_id is not None


def _ne_fields(client, fy, headers):
    tax = client.get(_url(fy, "/tax"), headers=headers).json()["tax"]
    ne = tax["ne"]
    # the sums follow the form
    assert ne["R33"] == ne["R12"] + ne["R13"] - ne["R14"] - ne["R24"] + ne["R32"]
    assert ne["R42"] == ne["R33"] - ne["R34"] + ne["R40"] - ne["R41"]
    assert ne["R47"] - ne["R48"] == ne["R42"] - ne["R43"]
    return tax, ne


def test_sole_trader_contribution_category_and_last_years_figures(client, auth_headers, db_session, ef, tmp_path):
    from app.services import archive_export_service as export_svc
    from app.services import archive_import_service as import_svc
    from tests.services.test_archive_roundtrip import _fresh_session

    company, fy = ef
    client.post(_url(fy, "/start"), headers=auth_headers)

    def save(**body):
        r = client.patch(_url(fy), json=body, headers=auth_headers)
        assert r.status_code == 200, r.text
        return _ne_fields(client, fy, auth_headers)

    def sru_file():
        db_session.expire_all()
        year = db_session.get(FiscalYear, fy.id)
        decl = declaration_service.declaration(db_session, company, year, svc.get_closing(db_session, year))
        return sru_service.blanketter_sru(
            company, declaration_service.sru_blocks(decl), "2025P4", year.start_date, year.end_date
        ).decode("iso-8859-1")

    tax, ne = save(pfond_choice="none")
    assert ne["R12"] == 312500 and ne["R43"] == 78125  # 25 %
    assert tax["contribution_category"]["key"] == "full" and tax["contribution_category"]["source"] == "birth_year"
    assert tax["ink1"]["point"] == "10.1" and tax["ne_from_previous_closing"] is None
    assert not any(tax["ne_overridden"].values())

    # every figure from last year changes the result
    tax, ne = save(
        previous_loss_override=12500,
        ne_fund_reversal=20000,
        ne_previous_self_employment_deduction=30000,
        ne_assessed_contributions=25000,
    )
    assert ne["R42"] == 325000 and ne["R43"] == 81250 and ne["R47"] == 243750
    assert all(tax["ne_overridden"].values())

    tax, ne = save(ne_contribution_category="pension_only")
    assert ne["R43"] == 32500 and tax["contribution_category"]["source"] == "chosen"
    tax, ne = save(ne_contribution_category="none")
    assert ne["R43"] == 0

    # passive: 20 %, point 10.3 and a cross in the SRU file
    tax, ne = save(ne_contribution_category="passive")
    assert ne["R43"] == 65000 and tax["ink1"]["point"] == "10.3"
    sru = sru_file()
    assert "#UPPGIFT 7021 X\r\n" in sru and "#UPPGIFT 7714 65000" in sru and "#UPPGIFT 7630 260000" in sru
    assert client.patch(_url(fy), json={"ne_contribution_category": "x"}, headers=auth_headers).status_code == 422

    # the choice follows the company in the archive
    path = tmp_path / "ef.zip"
    export_svc.export_archive(db_session, path, scope="company", company_ids=[company.id], uploads_dir=tmp_path)
    target = _fresh_session()
    import_svc.load_archive(target, import_svc.verify_archive(path), uploads_target=tmp_path / "u2", import_users=False)
    target.commit()
    assert target.query(YearEndClosing).one().ne_contribution_category == "passive"

    # empty gives Reknir's suggestion back
    tax, ne = save(ne_contribution_category=None)
    assert tax["contribution_category"]["key"] == "full"
    assert "#UPPGIFT 7021" not in sru_file()

    # under 1 000 kr no contributions are charged: nothing is deducted
    tax, ne = save(ne_assessed_contributions=349001)
    assert ne["R42"] == 999 and ne["R43"] == 0 and ne["R47"] == 999 and tax["contribution_category"]["below_floor"]
    tax, ne = save(ne_assessed_contributions=349000)
    assert ne["R42"] == 1000 and ne["R43"] == 250 and not tax["contribution_category"]["below_floor"]

    # a deficit goes to R48 and point 10.2
    tax, ne = save(ne_assessed_contributions=360000)
    assert ne["R42"] == -10000 and ne["R48"] == 10000 and ne["R47"] == 0 and tax["ink1"]["point"] == "10.2"


def test_sole_trader_kind_of_annual_accounts_and_adjustments(client, auth_headers, db_session, ef):
    company, fy = ef
    _account(db_session, company, fy, 2710, "Personalskatt")
    _account(db_session, company, fy, 7411, "Pensionspremier")
    _account(db_session, company, fy, 6982, "Föreningsavgifter, ej avdragsgilla")
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 12, 1),
        [
            PostingLine(6982, debit=D("500")),
            PostingLine(7411, debit=D("1000")),
            PostingLine(2640, debit=D("300")),
            PostingLine(2710, credit=D("900")),
            PostingLine(1930, credit=D("900")),
        ],
    )
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)

    def fields():
        db_session.expire_all()
        year = db_session.get(FiscalYear, fy.id)
        decl = declaration_service.declaration(db_session, company, year, svc.get_closing(db_session, year))
        rows = {f["row"]: f["amount"] for f in decl["blocks"][0]["fields"]}
        assert rows["R11"] == rows["R12"]
        return rows, decl["crosses"]

    tax, ne = _ne_fields(client, fy, auth_headers)
    assert ne["R13"] == 500
    # the owner pays the pension tax, so it is an own contribution and not a debt
    assert tax["pension_tax"]["to_book"] == 243
    entry = next(
        e
        for e in client.get(_url(fy, "/plan"), headers=auth_headers).json()["closing_entries"]
        if e["key"] == "pension_tax"
    )
    assert {(line["account_number"], line["debit"], line["credit"]) for line in entry["lines"]} == {
        (7533, 243, 0),
        (2018, 0, 243),
    }

    # förenklat: the VAT claim is not set off against the tax on salaries
    assert tax["simplified_accounts"]["value"] is True and tax["simplified_accounts"]["suggested"] is True
    rows, crosses = fields()
    assert rows["B8"] == 300 and rows["B14"] == 900 and "B16" not in rows and crosses == []

    tax = _save(client, auth_headers, fy, ne_simplified_accounts=False, non_deductible_extra=100)["tax"]
    assert tax["ne"]["R13"] == 600 and tax["simplified_accounts"]["value"] is False
    rows, crosses = fields()
    assert rows["B16"] == 600 and "B14" not in rows and "B8" not in rows and crosses == ["7023"]

    # above three million in turnover the ordinary kind is suggested
    _post(
        db_session,
        company,
        db_session.get(FiscalYear, fy.id),
        date(2025, 12, 2),
        [PostingLine(1930, debit=D("2600001")), PostingLine(3001, credit=D("2600001"))],
    )
    db_session.commit()
    tax = _save(client, auth_headers, fy, ne_simplified_accounts=None)["tax"]
    assert tax["simplified_accounts"]["suggested"] is False and tax["simplified_accounts"]["value"] is False


def test_sole_trader_does_not_book_tax_or_funds(client, auth_headers, db_session, ef):
    company, fy = ef
    _account(db_session, company, fy, 8811, "Avsättning till periodiseringsfond")
    _account(db_session, company, fy, 8910, "Skatt")
    _account(db_session, company, fy, 2125, "Periodiseringsfond 2025")
    db_session.commit()
    _post(
        db_session,
        company,
        fy,
        date(2025, 12, 1),
        [PostingLine(8811, debit=D("500")), PostingLine(8910, debit=D("100")), PostingLine(2125, credit=D("600"))],
    )
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    checks = {c["code"]: c for c in client.get(_url(fy, "/checks"), headers=auth_headers).json()["checks"]}
    assert checks["manual_tax"]["severity"] == "blocking" and checks["manual_fund"]["severity"] == "blocking"


def test_sole_trader_needs_a_calendar_year(client, auth_headers, db_session, factory, test_user):
    company = factory.create_company(
        name="Brutet", org_number="850312-9999", user=test_user, company_form=CompanyForm.SOLE_TRADER
    )
    fy = FiscalYear(
        company_id=company.id, year=2024, label="2024/2025", start_date=date(2024, 5, 1), end_date=date(2025, 4, 30)
    )
    db_session.add(fy)
    db_session.commit()
    client.post(_url(fy, "/start"), headers=auth_headers)
    checks = client.get(_url(fy, "/checks"), headers=auth_headers).json()
    assert next(c for c in checks["checks"] if c["code"] == "calendar_year")["severity"] == "blocking"


def test_closing_survives_an_archive_roundtrip(client, auth_headers, db_session, ab, tmp_path):
    from app.services import archive_export_service as export_svc
    from app.services import archive_import_service as import_svc
    from tests.services.test_archive_roundtrip import _fresh_session

    company, fy = ab
    _prepare(client, auth_headers, fy)
    assert client.post(_url(fy, "/complete"), json={"confirm": True}, headers=auth_headers).status_code == 200
    path = tmp_path / "a.zip"
    export_svc.export_archive(db_session, path, scope="company", company_ids=[company.id], uploads_dir=tmp_path)
    archive = import_svc.verify_archive(path)
    target = _fresh_session()
    import_svc.load_archive(target, archive, uploads_target=tmp_path / "u2", import_users=False)
    target.commit()
    closing = target.query(YearEndClosing).one()
    assert closing.status == "completed" and len(closing.get_list("verification_ids")) == 7
    assert closing.get_summary()["final_result"] == 133130
    assert target.query(FixedAsset).count() == 3 and target.query(FixedAssetDepreciation).count() == 3
    imported = {v.id for v in target.query(Verification)}
    assert set(closing.get_list("all_verification_ids")) <= imported
