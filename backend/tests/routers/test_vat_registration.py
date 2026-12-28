"""A company that is not registered for VAT may not deduct input VAT and may not charge VAT (13 kap. ML)."""

import itertools
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.company import AccountingBasis, CompanyForm, PaymentType
from app.models.customer import Customer, Supplier
from app.models.invoice import SupplierInvoice
from app.models.verification import TransactionLine, Verification
from app.services import default_account_service, fiscal_year_service, invoice_service
from app.services.account_service import account_type_for_number

D = Decimal
ACCOUNTS = [
    (1510, "Kundfordringar"),
    (1930, "Företagskonto"),
    (2440, "Leverantörsskulder"),
    (2611, "Utgående moms 25 %"),
    (2640, "Ingående moms"),
    (2890, "Övriga kortfristiga skulder"),
    (3001, "Försäljning 25 %"),
    (3004, "Försäljning momsfri"),
    (5410, "Förbrukningsinventarier"),
    (6570, "Bankkostnader"),
]


@pytest.fixture
def make(db_session, factory, test_user):
    org_numbers = itertools.count(1111111111)

    def company(registered: bool, basis=AccountingBasis.ACCRUAL, form=CompanyForm.LIMITED_COMPANY):
        company = factory.create_company(
            org_number=str(next(org_numbers)),
            user=test_user,
            is_vat_registered=registered,
            accounting_basis=basis,
            company_form=form,
            payment_type=PaymentType.BANKGIRO,
            bankgiro_number="123-4567",
        )
        year = factory.create_fiscal_year(company, year=2025)
        for number, name in ACCOUNTS:
            db_session.add(
                Account(
                    company_id=company.id,
                    fiscal_year_id=year.id,
                    account_number=number,
                    name=name,
                    account_type=account_type_for_number(number),
                )
            )
        db_session.add(Customer(company_id=company.id, name="Kund"))
        db_session.add(Supplier(company_id=company.id, name="Leverantör"))
        db_session.commit()
        default_account_service.initialize_default_accounts_from_existing(db_session, company.id, year.id)
        return company, year

    return company


def _id(db, year, number):
    return db.query(Account).filter_by(fiscal_year_id=year.id, account_number=number).one().id


def _lines(db, verification_id):
    rows = (
        db.query(Account.account_number, TransactionLine.debit, TransactionLine.credit)
        .join(TransactionLine, TransactionLine.account_id == Account.id)
        .filter(TransactionLine.verification_id == verification_id)
    )
    return {(number, float(debit), float(credit)) for number, debit, credit in rows}


def _supplier_invoice(client, db, company, year, headers, invoice_date="2025-05-02"):
    supplier = db.query(Supplier).filter_by(company_id=company.id).one()
    response = client.post(
        "/api/supplier-invoices/",
        json={
            "company_id": company.id,
            "supplier_id": supplier.id,
            "supplier_invoice_number": "77",
            "invoice_date": invoice_date,
            "due_date": invoice_date,
            "supplier_invoice_lines": [
                {
                    "description": "Notställ",
                    "quantity": 1,
                    "unit_price": 800,
                    "vat_rate": 25,
                    "account_id": _id(db, year, 5410),
                }
            ],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    invoice_id = response.json()["id"]
    response = client.post(f"/api/supplier-invoices/{invoice_id}/register", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _pay(client, invoice, headers, **body):
    response = client.post(f"/api/supplier-invoices/{invoice['id']}/mark-paid", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("form", [CompanyForm.LIMITED_COMPANY, CompanyForm.SOLE_TRADER])
@pytest.mark.parametrize(
    "registered,cost",
    [(True, {(5410, 800, 0), (2640, 200, 0)}), (False, {(5410, 1000, 0)})],
)
def test_supplier_invoice(client, db_session, auth_headers, make, form, registered, cost):
    # accrual: booked when the invoice is registered
    company, year = make(registered, AccountingBasis.ACCRUAL, form)
    invoice = _supplier_invoice(client, db_session, company, year, auth_headers)
    assert _lines(db_session, invoice["invoice_verification_id"]) == cost | {(2440, 0, 1000)}
    paid = _pay(client, invoice, auth_headers, paid_date="2025-05-30")
    assert _lines(db_session, paid["payments"][0]["verification_id"]) == {(2440, 1000, 0), (1930, 0, 1000)}

    # cash: booked when it is paid
    company, year = make(registered, AccountingBasis.CASH, form)
    invoice = _supplier_invoice(client, db_session, company, year, auth_headers)
    assert invoice["invoice_verification_id"] is None
    paid = _pay(client, invoice, auth_headers, paid_date="2025-05-30")
    assert _lines(db_session, paid["payments"][0]["verification_id"]) == cost | {(1930, 0, 1000)}

    db_session.expire_all()
    for account in db_session.query(Account).filter_by(fiscal_year_id=year.id):
        booked = sum(line.debit - line.credit for line in account.transaction_lines)
        assert account.current_balance == booked, account.account_number


def test_part_payment_of_supplier_invoice_balances(client, db_session, auth_headers, make):
    company, year = make(False, AccountingBasis.CASH)
    invoice = _supplier_invoice(client, db_session, company, year, auth_headers)
    paid = _pay(client, invoice, auth_headers, paid_date="2025-05-30", paid_amount=333.33)
    assert _lines(db_session, paid["payments"][0]["verification_id"]) == {(5410, 333.33, 0), (1930, 0, 333.33)}


@pytest.mark.parametrize(
    "registered,cost",
    [(True, {(5410, 800, 0), (2640, 200, 0)}), (False, {(5410, 1000, 0)})],
)
def test_expense(client, db_session, auth_headers, make, registered, cost):
    company, year = make(registered)
    body = {
        "company_id": company.id,
        "employee_name": "Anna",
        "expense_date": "2025-05-02",
        "description": "Notställ",
        "amount": 1000,
        "vat_amount": 200,
        "expense_account_id": _id(db_session, year, 5410),
        # a VAT account is not needed when there is nothing to deduct
        "vat_account_id": _id(db_session, year, 2640) if registered else None,
    }
    expense = client.post("/api/expenses/", json=body, headers=auth_headers).json()
    client.post(f"/api/expenses/{expense['id']}/approve", headers=auth_headers)
    response = client.post(
        f"/api/expenses/{expense['id']}/book",
        params={"employee_payable_account_id": _id(db_session, year, 2890)},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert _lines(db_session, response.json()["verification_id"]) == cost | {(2890, 0, 1000)}


def test_expense_with_vat_still_needs_a_vat_account_when_registered(client, db_session, auth_headers, make):
    company, year = make(True)
    body = {
        "company_id": company.id,
        "employee_name": "Anna",
        "expense_date": "2025-05-02",
        "description": "Notställ",
        "amount": 1000,
        "vat_amount": 200,
        "expense_account_id": _id(db_session, year, 5410),
    }
    expense = client.post("/api/expenses/", json=body, headers=auth_headers).json()
    client.post(f"/api/expenses/{expense['id']}/approve", headers=auth_headers)
    response = client.post(
        f"/api/expenses/{expense['id']}/book",
        params={"employee_payable_account_id": _id(db_session, year, 2890)},
        headers=auth_headers,
    )
    assert response.status_code == 400


def _customer_invoice(client, db, company, headers, vat_rate):
    customer = db.query(Customer).filter_by(company_id=company.id).one()
    return client.post(
        "/api/invoices/",
        json={
            "company_id": company.id,
            "customer_id": customer.id,
            "invoice_date": "2025-05-02",
            "due_date": "2025-06-01",
            "invoice_lines": [{"description": "Lektion", "quantity": 1, "unit_price": 500, "vat_rate": vat_rate}],
        },
        headers=headers,
    )


def test_customer_invoice_with_vat_is_refused(client, db_session, auth_headers, make):
    company, _ = make(False)
    response = _customer_invoice(client, db_session, company, auth_headers, 25)
    assert response.status_code == 400
    assert "inte momsregistrerat" in response.json()["detail"]
    assert _customer_invoice(client, db_session, company, auth_headers, 0).status_code == 201

    company, _ = make(True)
    assert _customer_invoice(client, db_session, company, auth_headers, 25).status_code == 201


def test_old_draft_with_vat_cannot_be_sent(client, db_session, auth_headers, make):
    company, _ = make(True)
    invoice = _customer_invoice(client, db_session, company, auth_headers, 25).json()
    company.is_vat_registered = False
    db_session.commit()
    response = client.post(f"/api/invoices/{invoice['id']}/send", headers=auth_headers)
    assert response.status_code == 400
    assert "inte momsregistrerat" in response.json()["detail"]
    assert db_session.query(Verification).count() == 0


@pytest.mark.parametrize("booked_before_the_rule", [False, True])
def test_cash_method_cutoff(client, db_session, auth_headers, make, booked_before_the_rule):
    """An unpaid supplier invoice at the end of the year, already paid in January."""
    company, year = make(False, AccountingBasis.CASH, CompanyForm.SOLE_TRADER)
    invoice = _supplier_invoice(client, db_session, company, year, auth_headers, "2025-12-12")
    next_year, _ = fiscal_year_service.ensure_next_fiscal_year(db_session, year)
    company.is_vat_registered = booked_before_the_rule  # then the VAT of the payment was put on 2640
    db_session.commit()
    paid = _pay(client, invoice, auth_headers, paid_date="2026-01-10")
    has_vat = any(number == 2640 for number, *_ in _lines(db_session, paid["payments"][0]["verification_id"]))
    assert has_vat == booked_before_the_rule
    company.is_vat_registered = False
    db_session.commit()

    client.post(f"/api/fiscal-years/{year.id}/closing/start", headers=auth_headers)
    url = f"/api/fiscal-years/{year.id}/closing/cash-method-cutoff"
    assert client.get(url, headers=auth_headers).json()["candidates"][0]["open_vat"] == 0
    response = client.post(url, headers=auth_headers)
    assert response.status_code == 200, response.text
    booked = db_session.get(SupplierInvoice, invoice["id"]).invoice_verification_id
    assert _lines(db_session, booked) == {(5410, 1000, 0), (2440, 0, 1000)}

    # the cost is in 2025 only, and nothing is left on 2640
    db_session.expire_all()
    balances = {
        a.account_number: a.current_balance for a in db_session.query(Account).filter_by(fiscal_year_id=next_year.id)
    }
    assert balances[5410] == 0 and balances.get(2640, 0) == 0
    assert balances[1930] == -1000


def test_cost_and_input_vat(make):
    registered, _ = make(True)
    other, _ = make(False)
    assert invoice_service.cost_and_input_vat(registered, D("800"), D("200")) == (D("800"), D("200"))
    assert invoice_service.cost_and_input_vat(other, D("800"), D("200")) == (D("1000"), D("0"))


# --- The same invoice twice ---


def _register(client, company_id, supplier_id, number, headers, **extra):
    return client.post(
        "/api/supplier-invoices/",
        json={
            "company_id": company_id,
            "supplier_id": supplier_id,
            "supplier_invoice_number": number,
            "invoice_date": "2025-05-02",
            "due_date": "2025-06-01",
            "supplier_invoice_lines": [{"description": "Rör", "unit_price": 1000, "vat_rate": 25}],
            **extra,
        },
        headers=headers,
    )


def test_duplicate_supplier_invoice(client, db_session, auth_headers, make):
    company, _ = make(True)
    supplier = db_session.query(Supplier).filter_by(company_id=company.id).one()
    other = Supplier(company_id=company.id, name="Annan leverantör")
    db_session.add(other)
    db_session.commit()

    first = _register(client, company.id, supplier.id, "F-77", auth_headers)
    assert first.status_code == 201
    response = _register(client, company.id, supplier.id, " f-77 ", auth_headers)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "F-77 från Leverantör finns redan" in detail and "2025-05-02" in detail
    assert db_session.query(SupplierInvoice).count() == 1

    # another number, another supplier, or on purpose
    assert _register(client, company.id, supplier.id, "F-78", auth_headers).status_code == 201
    assert _register(client, company.id, other.id, "F-77", auth_headers).status_code == 201
    assert _register(client, company.id, supplier.id, "F-77", auth_headers, allow_duplicate=True).status_code == 201


def test_cancelled_supplier_invoice_is_not_a_duplicate(client, db_session, auth_headers, make):
    company, _ = make(True)
    supplier = db_session.query(Supplier).filter_by(company_id=company.id).one()
    first = _register(client, company.id, supplier.id, "F-77", auth_headers).json()
    assert client.post(f"/api/supplier-invoices/{first['id']}/cancel", headers=auth_headers).status_code == 200
    assert _register(client, company.id, supplier.id, "F-77", auth_headers).status_code == 201


def test_supplier_must_belong_to_the_company(client, db_session, auth_headers, make):
    company, _ = make(True)
    other, _ = make(True)
    foreign = db_session.query(Supplier).filter_by(company_id=other.id).one()
    assert _register(client, company.id, foreign.id, "1", auth_headers).status_code == 404


# --- Search among verifications ---


def test_search_verifications(client, db_session, auth_headers, make):
    company, year = make(True)
    bank, cost = _id(db_session, year, 1930), _id(db_session, year, 5410)
    fee = _id(db_session, year, 6570)

    def book(text, account_id, line_text=None):
        lines = [
            {"account_id": account_id, "debit": 100, "credit": 0, "description": line_text},
            {"account_id": bank, "debit": 0, "credit": 100},
        ]
        body = {
            "company_id": company.id,
            "fiscal_year_id": year.id,
            "series": "A",
            "transaction_date": date(2025, 5, 2).isoformat(),
            "description": text,
            "transaction_lines": lines,
        }
        response = client.post("/api/verifications/", json=body, headers=auth_headers)
        assert response.status_code == 201, response.text

    book("Inköp Thomann", cost, "Notställ")
    book("Bankavgift 100%", fee)

    def found(**params):
        response = client.get("/api/verifications/", params={"company_id": company.id, **params}, headers=auth_headers)
        assert response.status_code == 200, response.text
        return [v["description"] for v in response.json()]

    assert found(search="thomann") == ["Inköp Thomann"]
    assert found(search="notställ") == ["Inköp Thomann"]
    assert found(search="a2") == ["Bankavgift 100%"]
    assert found(search="0%") == ["Bankavgift 100%"]  # not a wildcard
    assert found(search="%") == ["Bankavgift 100%"]
    assert found(search="saknas") == []
    assert found(account_number=5410) == ["Inköp Thomann"]
    assert len(found(account_number=1930)) == 2
    assert found(account_number=1930, search="bank") == ["Bankavgift 100%"]
    assert found(account_number=9999) == []
