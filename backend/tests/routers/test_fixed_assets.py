"""Fixed asset register: plan, register per year, reconciliation, booking and disposal.

The figures are the mockup's: a laptop, office furniture and a printer.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account, AccountType
from app.models.fiscal_year import FiscalYear
from app.models.fixed_asset import FixedAsset
from app.services import fixed_asset_service as fas
from app.services import ledger_service
from app.services.ledger_service import PostingLine


@pytest.fixture
def books(db_session, test_company_with_fiscal_year):
    """FY 2025 with the two older assets already in the opening balances."""
    company, fy = test_company_with_fiscal_year
    for number, name, kind, ib in [
        (1220, "Inventarier och verktyg", AccountType.ASSET, Decimal("80000")),
        (1229, "Ackumulerade avskrivningar på inventarier och verktyg", AccountType.ASSET, Decimal("-18133")),
        (1930, "Bank", AccountType.ASSET, Decimal("200000")),
        (2611, "Utgående moms 25 %", AccountType.EQUITY_LIABILITY, Decimal("0")),
        (2640, "Ingående moms", AccountType.EQUITY_LIABILITY, Decimal("0")),
    ]:
        db_session.add(
            Account(
                company_id=company.id,
                fiscal_year_id=fy.id,
                account_number=number,
                name=name,
                account_type=kind,
                opening_balance=ib,
                current_balance=ib,
            )
        )
    db_session.commit()
    return company, fy


def _asset(client, headers, company, **kw):
    body = {"company_id": company.id, "category": "inventarier", "useful_life_months": 60, **kw}
    r = client.post("/api/fixed-assets/", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def three_assets(client, auth_headers, db_session, books):
    company, fy = books
    laptop = _asset(
        client, auth_headers, company, name="Bärbar dator", acquisition_date="2024-03-15", acquisition_cost="32000"
    )
    furniture = _asset(
        client, auth_headers, company, name="Kontorsmöbler", acquisition_date="2023-09-01", acquisition_cost="48000"
    )
    # the printer is bought in 2025
    purchase = ledger_service.post_verification(
        db_session,
        company_id=company.id,
        fiscal_year=fy,
        series="A",
        transaction_date=date(2025, 6, 10),
        description="Skrivare",
        lines=[
            PostingLine(1220, debit=Decimal("18500")),
            PostingLine(2640, debit=Decimal("4625")),
            PostingLine(1930, credit=Decimal("23125")),
        ],
    )
    db_session.commit()
    printer = _asset(
        client,
        auth_headers,
        company,
        name="Skrivare",
        acquisition_date="2025-06-10",
        acquisition_cost="18500",
        purchase_verification_id=purchase.id,
    )
    return company, fy, laptop, furniture, printer


def test_plan_is_linear_per_month_and_adds_up(three_assets):
    *_, laptop, _, _ = three_assets
    plan = [
        (row["label"], row["depreciation"], row["accumulated"], row["book_value"], row["status"])
        for row in laptop["plan"]
    ]
    assert plan == [
        ("2024", 5333, 5333, 26667, "plan"),
        ("2025", 6400, 11733, 20267, "pending"),
        ("2026", 6400, 18133, 13867, "plan"),
        ("2027", 6400, 24533, 7467, "plan"),
        ("2028", 6400, 30933, 1067, "plan"),
        ("2029", 1067, 32000, 0, "plan"),
    ]


def test_register_for_the_year_and_reconciliation(client, auth_headers, three_assets):
    company, fy, *_ = three_assets
    r = client.get(
        "/api/fixed-assets/", params={"company_id": company.id, "fiscal_year_id": fy.id}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    register = r.json()
    rows = {a["name"]: a["year"] for a in register["assets"]}
    assert rows["Skrivare"]["depreciation"] == 2158 and rows["Skrivare"]["book_value_end"] == 16342
    assert rows["Kontorsmöbler"]["accumulated_end"] == 22400
    assert register["totals"] == {
        "acquisition_cost": 98500,
        "depreciation": 18158,
        "accumulated_end": 36291,
        "book_value_end": 62209,
    }
    assert register["depreciation_booked"] is False
    assert register["half_price_base_amount"] == 29400
    recon = {row["account_number"]: row for row in register["reconciliation"]}
    assert recon[1220]["register"] == 98500 and recon[1220]["ledger"] == 98500
    assert recon[1229]["register"] == 18133 and recon[1229]["ledger"] == 18133
    assert register["reconciled"] is True
    assert next(a for a in register["assets"] if a["name"] == "Skrivare")["purchase_verification_label"] == "A1"


def test_closing_books_the_pending_depreciation(client, auth_headers, db_session, three_assets):
    company, fy, *_ = three_assets
    pending = fas.pending_depreciation(db_session, company.id, fy)
    assert sum(amount for _, amount in pending) == Decimal("18158")
    lines = fas.depreciation_posting_lines(pending)
    assert [(line.account_number, line.debit, line.credit) for line in lines] == [
        (7832, Decimal("18158"), Decimal("0")),
        (1229, Decimal("0"), Decimal("18158")),
    ]
    verification = ledger_service.post_verification(
        db_session,
        company_id=company.id,
        fiscal_year=fy,
        series="B",
        transaction_date=fy.end_date,
        description="Avskrivningar",
        lines=lines,
        year_end=True,
    )
    fas.record_booked_depreciation(db_session, pending, fy, verification)
    db_session.commit()

    register = client.get(
        "/api/fixed-assets/", params={"company_id": company.id, "fiscal_year_id": fy.id}, headers=auth_headers
    ).json()
    assert register["depreciation_booked"] is True and register["reconciled"] is True
    assert {r["account_number"]: r["ledger"] for r in register["reconciliation"]}[1229] == 36291
    assert fas.pending_depreciation(db_session, company.id, fy) == []

    # the plan now says the year is booked, and the figures can no longer change
    laptop = next(a for a in register["assets"] if a["name"] == "Bärbar dator")
    detail = client.get(f"/api/fixed-assets/{laptop['id']}", headers=auth_headers).json()
    assert [row["status"] for row in detail["plan"]][:2] == ["plan", "booked"]
    blocked = client.patch(f"/api/fixed-assets/{laptop['id']}", json={"useful_life_months": 36}, headers=auth_headers)
    assert blocked.status_code == 400 and "bokförda" in blocked.json()["detail"]
    renamed = client.patch(f"/api/fixed-assets/{laptop['id']}", json={"name": "Laptop"}, headers=auth_headers)
    assert renamed.status_code == 200 and renamed.json()["name"] == "Laptop"
    assert client.delete(f"/api/fixed-assets/{laptop['id']}", headers=auth_headers).status_code == 400

    # reversing the closing entry forgets the booking again
    assert fas.remove_booked_depreciation(db_session, verification.id) == 3


def test_sale_books_depreciation_until_the_month_before_and_the_loss(client, auth_headers, db_session, three_assets):
    company, fy, _, furniture, _ = three_assets
    r = client.post(
        f"/api/fixed-assets/{furniture['id']}/dispose",
        json={"disposed_date": "2025-07-15", "sale_amount": "20000", "vat_amount": "5000"},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["disposed_date"] == "2025-07-15" and r.json()["disposal_amount"] == 20000

    asset = db_session.get(FixedAsset, furniture["id"])
    verification = db_session.get(ledger_service.Verification, asset.disposal_verification_id)
    lines = {line.account.account_number: (line.debit, line.credit) for line in verification.transaction_lines}
    assert lines == {
        7832: (Decimal("4800"), Decimal("0")),  # January-June
        1229: (Decimal("12800"), Decimal("0")),  # booked through 2024
        1930: (Decimal("25000"), Decimal("0")),
        1220: (Decimal("0"), Decimal("48000")),
        2611: (Decimal("0"), Decimal("5000")),
        7973: (Decimal("10400"), Decimal("0")),  # book value 30 400, sold for 20 000
    }
    # the closing does not depreciate it again, and the register still reconciles
    assert furniture["id"] not in [a.id for a, _ in fas.pending_depreciation(db_session, company.id, fy)]
    register = client.get(
        "/api/fixed-assets/", params={"company_id": company.id, "fiscal_year_id": fy.id}, headers=auth_headers
    ).json()
    assert register["totals"]["acquisition_cost"] == 50500
    assert register["reconciled"] is True
    again = client.post(
        f"/api/fixed-assets/{furniture['id']}/dispose", json={"disposed_date": "2025-08-01"}, headers=auth_headers
    )
    assert again.status_code == 400


def test_scrapping_without_payment_books_the_rest_as_loss(client, auth_headers, db_session, three_assets):
    _, _, laptop, _, _ = three_assets
    r = client.post(
        f"/api/fixed-assets/{laptop['id']}/dispose", json={"disposed_date": "2025-01-20"}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    asset = db_session.get(FixedAsset, laptop["id"])
    verification = db_session.get(ledger_service.Verification, asset.disposal_verification_id)
    assert verification.description == "Utrangering av Bärbar dator"
    lines = {line.account.account_number: (line.debit, line.credit) for line in verification.transaction_lines}
    assert lines[7973] == (Decimal("26667"), Decimal("0"))
    assert 7832 not in lines  # disposed in January: no depreciation this year


def test_unregistered_purchase_shows_in_the_reconciliation(client, auth_headers, db_session, books):
    company, fy = books
    ledger_service.post_verification(
        db_session,
        company_id=company.id,
        fiscal_year=fy,
        series="A",
        transaction_date=date(2025, 4, 1),
        description="Kaffemaskin",
        lines=[PostingLine(1220, debit=Decimal("35000")), PostingLine(1930, credit=Decimal("35000"))],
    )
    db_session.commit()
    candidates = client.get(
        "/api/fixed-assets/purchase-candidates",
        params={"company_id": company.id, "fiscal_year_id": fy.id},
        headers=auth_headers,
    ).json()
    assert [(c["label"], c["amount"]) for c in candidates] == [("A1", 35000)]
    register = client.get(
        "/api/fixed-assets/", params={"company_id": company.id, "fiscal_year_id": fy.id}, headers=auth_headers
    ).json()
    assert register["reconciled"] is False
    assert {r["account_number"]: r["difference"] for r in register["reconciliation"]}[1220] == 115000


def test_asset_taken_over_from_another_program(db_session, books):
    company, fy = books
    asset = FixedAsset(
        company_id=company.id,
        name="Maskin",
        acquisition_date=date(2020, 1, 1),
        acquisition_cost=Decimal("60000"),
        residual_value=Decimal("0"),
        useful_life_months=60,
        opening_accumulated_depreciation=Decimal("48000"),
        opening_accumulated_as_of=date(2023, 12, 31),
    )
    fas.apply_category(asset, "maskiner")
    fas.validate(asset)
    db_session.add(asset)
    db_session.flush()
    fy2024 = FiscalYear(
        company_id=company.id, year=2024, label="2024", start_date=date(2024, 1, 1), end_date=date(2024, 12, 31)
    )
    db_session.add(fy2024)
    db_session.flush()
    assert fas.year_figures(asset, fy2024).depreciation == Decimal("12000")
    assert fas.year_figures(asset, fy).depreciation == Decimal("0")
    assert [r["label"] for r in fas.plan(db_session, asset)][-1] == "2024"


def test_residual_value_and_validation(db_session, books):
    company, _ = books
    asset = FixedAsset(
        company_id=company.id,
        name="Bil",
        acquisition_date=date(2025, 1, 1),
        acquisition_cost=Decimal("50000"),
        residual_value=Decimal("5000"),
        useful_life_months=60,
    )
    fas.apply_category(asset, "bilar")
    fas.validate(asset)
    assert (asset.asset_account, asset.accumulated_account, asset.expense_account) == (1240, 1249, 7834)
    assert fas.planned_for_period(asset, date(2025, 1, 1), date(2025, 12, 31)) == Decimal("9000")

    asset.residual_value = Decimal("50000")
    with pytest.raises(ValueError, match="Restvärdet"):
        fas.validate(asset)
    with pytest.raises(ValueError, match="Okänd typ"):
        fas.apply_category(asset, "flygplan")


def test_other_companies_cannot_see_the_register(client, auth_headers, factory, test_user):
    other = factory.create_company(name="Annat AB", org_number="556000-0001")
    other_fy = factory.create_fiscal_year(other)
    r = client.get(
        "/api/fixed-assets/", params={"company_id": other.id, "fiscal_year_id": other_fy.id}, headers=auth_headers
    )
    assert r.status_code == 403


def test_asset_bought_on_another_12xx_account_stays_there(client, auth_headers, db_session, books):
    """1221 has no category of its own: the purchase is proposed, and without an asset
    in the register the reconciliation says so (no depreciation would be booked)."""
    company, fy = books
    for number, name in [(1221, "Inventarier"), (1280, "Pågående nyanläggningar"), (1291, "Konst")]:
        db_session.add(
            Account(
                company_id=company.id,
                fiscal_year_id=fy.id,
                account_number=number,
                name=name,
                account_type=AccountType.ASSET,
                opening_balance=0,
                current_balance=0,
            )
        )
    db_session.commit()
    for number, amount in [(1221, "60000"), (1280, "9000"), (1291, "7000")]:
        ledger_service.post_verification(
            db_session,
            company_id=company.id,
            fiscal_year=fy,
            series="A",
            transaction_date=date(2025, 1, 2),
            description=f"Inköp {number}",
            lines=[PostingLine(number, debit=Decimal(amount)), PostingLine(1930, credit=Decimal(amount))],
        )
    db_session.commit()
    params = {"company_id": company.id, "fiscal_year_id": fy.id}

    candidates = client.get("/api/fixed-assets/purchase-candidates", params=params, headers=auth_headers).json()
    assert [(c["account_number"], c["category"], c["accumulated_account"]) for c in candidates] == [
        (1221, "inventarier", 1229)
    ]
    register = client.get("/api/fixed-assets/", params=params, headers=auth_headers).json()
    rows = {r["account_number"]: r for r in register["reconciliation"]}
    assert rows[1221]["ledger"] == 60000 and rows[1221]["register"] == 0
    assert 1280 not in rows and 1291 not in rows

    asset = _asset(
        client,
        auth_headers,
        company,
        name="Svarv",
        acquisition_date="2025-01-02",
        acquisition_cost="60000",
        purchase_verification_id=candidates[0]["verification_id"],
        asset_account=1221,
        accumulated_account=1229,
    )
    assert (asset["asset_account"], asset["accumulated_account"], asset["expense_account"]) == (1221, 1229, 7832)
    register = client.get("/api/fixed-assets/", params=params, headers=auth_headers).json()
    assert {r["account_number"]: r["difference"] for r in register["reconciliation"]}[1221] == 0
    assert fas.pending_depreciation(db_session, company.id, fy)[0][1] == Decimal("12000")


def test_category_and_accounts_for_a_purchase():
    assert fas.accounts_for_purchase(1250) == fas.CATEGORIES["datorer"]
    for number, key, accumulated in [
        (1211, "maskiner", 1219),
        (1226, "inventarier", 1229),
        (1231, "inventarier", 1239),
    ]:
        category = fas.accounts_for_purchase(number)
        assert (category.key, category.asset_account, category.accumulated_account) == (key, number, accumulated)


def test_assets_outside_the_register():
    """Immateriella tillgångar and ombyggnad av hyrd lokal: the user books the depreciation."""
    balances = {1040: Decimal("50000"), 1049: Decimal("-10000"), 1120: Decimal("30000"), 1130: Decimal("900000")}
    found = fas.outside_register(balances)
    assert [(i["accounts"], i["book_value"], i["expense_account"], i["accumulated_account"]) for i in found] == [
        ([1040], Decimal("40000"), 7810, 1049),
        ([1120], Decimal("30000"), 7840, 1129),
    ]
    # booked this year, or nothing left
    assert [i["accounts"] for i in fas.outside_register({**balances, 7814: Decimal("10000")})] == [[1120]]
    assert fas.outside_register({1040: Decimal("50000"), 1049: Decimal("-50000")}) == []
