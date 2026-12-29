"""The summary an AI gets of a company has to be right for that company and only for that one."""

import itertools
from datetime import date

import pytest

from app.models.account import Account
from app.models.company import AccountingBasis, CompanyForm, VATReportingPeriod
from app.models.customer import Customer, Supplier
from app.models.fiscal_year import FiscalYear
from app.models.invoice import Invoice, InvoiceStatus, PaymentStatus, SupplierInvoice
from app.services import ai_context_service, deadline_service, ledger_service
from app.services.account_service import account_type_for_number

TODAY = date(2025, 6, 10)
ORG_NUMBERS = itertools.count(5590000001)


@pytest.fixture
def make(client, db_session, factory, test_user, auth_headers):
    def company(form=CompanyForm.LIMITED_COMPANY, registered=True, basis=AccountingBasis.ACCRUAL, **kwargs):
        kwargs.setdefault("org_number", str(next(ORG_NUMBERS)))
        company = factory.create_company(
            user=test_user, company_form=form, is_vat_registered=registered, accounting_basis=basis, **kwargs
        )
        year = factory.create_fiscal_year(company, year=2025)
        response = client.post(
            f"/api/companies/{company.id}/seed-bas", params={"fiscal_year_id": year.id}, headers=auth_headers
        )
        assert response.status_code == 200, response.text
        return company, year

    return company


def rules(db_session, company):
    return "\n".join(ai_context_service.build(db_session, company, today=TODAY)["rules"])


@pytest.mark.parametrize("registered", [True, False])
@pytest.mark.parametrize("basis", list(AccountingBasis))
@pytest.mark.parametrize("form", list(CompanyForm))
def test_rules_follow_form_vat_and_method(db_session, make, form, registered, basis):
    company, _ = make(form, registered, basis)
    text = rules(db_session, company)
    ab = form == CompanyForm.LIMITED_COMPANY
    assert ("kredit 2893" in text) is ab and ("Bolagsskatten" in text) is ab
    assert ("kredit 2018" in text) is not ab and ("debet 2013 Övriga egna uttag," in text) is not ab
    assert ("omvänd betalningsskyldighet" in text) is registered
    assert ("får inte dras av" in text) is not registered
    assert ("Kontantmetoden" in text) is (basis == AccountingBasis.CASH)
    assert ("Faktureringsmetoden" in text) is (basis == AccountingBasis.ACCRUAL)
    # a cash company without VAT is not told about a VAT period
    assert ("Momsen hör till" in text) is (registered and basis == AccountingBasis.CASH)
    assert "saknas än i kontoplanen" not in text  # the chart new companies get has every account in the rules


def test_accounts_offered_match_the_settings(db_session, make):
    def numbers(company):
        context = ai_context_service.build(db_session, company, today=TODAY)
        return {a["account_number"] for a in context["default_accounts"]}

    assert {1510, 2440, 2611, 2640, 3001} <= numbers(make()[0])
    assert numbers(make(registered=False, basis=AccountingBasis.CASH)[0]) == set()
    assert numbers(make(registered=False)[0]) == {1510, 2440}


def test_a_chart_that_differs_from_bas_is_pointed_out(db_session, make):
    company, year = make(CompanyForm.SOLE_TRADER)
    chart = db_session.query(Account).filter(Account.fiscal_year_id == year.id)
    chart.filter(Account.account_number == 2013).one().name = "Överkursfond"
    chart.filter(Account.account_number == 2018).one().active = False
    db_session.commit()
    text = rules(db_session, company)
    assert "2013 Övriga egna uttag (heter ”Överkursfond” i kontoplanen)" in text
    assert "2018 Övriga egna insättningar (kontot saknas än i kontoplanen" in text


def test_personal_identity_number_is_left_out(client, auth_headers, make):
    company, _ = make(CompanyForm.SOLE_TRADER, org_number="800101-1234")
    response = client.get(f"/api/companies/{company.id}/ai-context", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert "800101" not in response.text and "8001011234" not in response.text
    assert response.json()["company"]["name"] == company.name

    company, _ = make(org_number="559123-4567")
    data = client.get(f"/api/companies/{company.id}/ai-context", headers=auth_headers).json()
    assert data["company"]["org_number"] == "559123-4567"


def test_open_period_invoices_and_what_is_missing(db_session, make):
    company, year = make()
    ledger_service.lock_period(db_session, company.id, date(2025, 3, 31), None)
    customer, supplier = Customer(company_id=company.id, name="K"), Supplier(company_id=company.id, name="L")
    db_session.add_all([customer, supplier])
    db_session.flush()

    def amounts(total, paid=0):
        return {"total_amount": total, "vat_amount": 0, "net_amount": total, "paid_amount": paid}

    issued = {"company_id": company.id, "invoice_date": date(2025, 5, 1), "status": InvoiceStatus.ISSUED}
    db_session.add_all(
        [
            Invoice(customer_id=customer.id, invoice_number=1, due_date=date(2025, 5, 31), **issued, **amounts(1000)),
            Invoice(
                customer_id=customer.id,
                invoice_number=2,
                due_date=date(2025, 6, 30),
                payment_status=PaymentStatus.PARTIALLY_PAID,
                **issued,
                **amounts(500, 200),
            ),
            Invoice(
                customer_id=customer.id,
                invoice_number=3,
                due_date=date(2025, 5, 31),
                payment_status=PaymentStatus.PAID,
                **issued,
                **amounts(700, 700),
            ),
            SupplierInvoice(
                company_id=company.id,
                supplier_id=supplier.id,
                our_invoice_number=1,
                supplier_invoice_number="A",
                invoice_date=date(2025, 6, 1),
                due_date=date(2025, 7, 1),
                status=InvoiceStatus.DRAFT,
                **amounts(100),
            ),
        ]
    )
    db_session.commit()
    context = ai_context_service.build(db_session, company, today=TODAY)
    assert context["locked_through"] == "2025-03-31" and context["first_open_date"] == "2025-04-01"
    assert "låst till och med 2025-03-31" in "\n".join(context["rules"])
    assert context["customer_invoices"] == {
        "unpaid_count": 2,
        "unpaid_amount": "1300.00",
        "overdue_count": 1,
        "overdue_amount": "1000.00",
        "drafts": 0,
    }
    assert context["supplier_invoices"]["drafts"] == 1 and context["supplier_invoices"]["unpaid_count"] == 0
    assert [y["label"] for y in context["fiscal_years"] if y["current"]] == ["2025"]

    later = ai_context_service.build(db_session, company, today=date(2026, 1, 2))
    assert any("inget räkenskapsår för 2026-01-02" in a for a in later["attention"])
    assert "2893" in "\n".join(later["rules"])  # still has the latest year's chart


def test_unknown_form_and_other_companies(client, db_session, factory, auth_headers, make):
    company, _ = make(form=None, org_number="222222-2222")
    context = ai_context_service.build(db_session, company, today=TODAY)
    assert context["company_form"] is None and "Bolagsform är inte vald" in context["attention"][0]

    other = factory.create_company(org_number="559999-0001")
    assert client.get(f"/api/companies/{other.id}/ai-context", headers=auth_headers).status_code == 403


# --- VAT once a year: the period is the fiscal year and the date depends on the form ---------------------------------


def yearly(db_session, company, today=date(2026, 1, 10)):
    items = deadline_service.upcoming_deadlines(db_session, company, today=today)
    return {d.title: d for d in items if d.kind == "vat"}


def test_yearly_vat_is_due_by_company_form(db_session, make):
    firm, _ = make(CompanyForm.SOLE_TRADER, vat_reporting_period=VATReportingPeriod.YEARLY)
    due = yearly(db_session, firm)["Momsdeklaration 2025"]
    assert due.due == date(2026, 5, 12) and "2026-02-26" in due.note

    limited, _ = make(vat_reporting_period=VATReportingPeriod.YEARLY)
    assert yearly(db_session, limited)["Momsdeklaration 2025"].due == date(2026, 8, 17)

    unknown, _ = make(form=None, org_number="222222-2222", vat_reporting_period=VATReportingPeriod.YEARLY)
    due = yearly(db_session, unknown)["Momsdeklaration 2025"]
    assert due.due == date(2026, 2, 26) and "Välj bolagsform" in due.note


def test_yearly_vat_is_due_earlier_after_eu_trade(db_session, make):
    firm, year = make(CompanyForm.SOLE_TRADER, vat_reporting_period=VATReportingPeriod.YEARLY)
    ledger_service.post_verification(
        db_session,
        company_id=firm.id,
        fiscal_year=year,
        series="A",
        transaction_date=date(2025, 4, 1),
        description="Rör från Tyskland",
        lines=[
            ledger_service.PostingLine(4515, debit=100),
            ledger_service.PostingLine(1930, credit=100),
        ],
    )
    due = yearly(db_session, firm)["Momsdeklaration 2025"]
    assert due.due == date(2026, 2, 26) and "EU-länder" in due.note


def test_yearly_vat_follows_a_broken_fiscal_year(client, auth_headers, db_session, factory, test_user):
    company = factory.create_company(
        org_number="559111-2222",
        user=test_user,
        company_form=CompanyForm.LIMITED_COMPANY,
        vat_reporting_period=VATReportingPeriod.YEARLY,
    )
    db_session.add(
        FiscalYear(
            company_id=company.id,
            year=2024,
            label="2024/2025",
            start_date=date(2024, 9, 1),
            end_date=date(2025, 8, 31),
        )
    )
    db_session.commit()
    due = yearly(db_session, company, today=date(2025, 10, 1))["Momsdeklaration 2024/2025"]
    assert (due.period_start, due.period_end, due.due) == (date(2024, 9, 1), date(2025, 8, 31), date(2026, 4, 13))
    periods = client.get(
        "/api/reports/vat-periods", params={"company_id": company.id, "year": 2025}, headers=auth_headers
    ).json()["periods"]
    assert periods == [
        {
            "name": "2024/2025 (Helår)",
            "start_date": "2024-09-01",
            "end_date": "2025-08-31",
            "period_type": "yearly",
        }
    ]


def test_monthly_vat_for_november_is_due_17_january():
    assert deadline_service.vat_due_date(date(2027, 11, 30)) == date(2028, 1, 17)


def test_seeded_chart_has_types_that_fit_the_numbers(db_session, make):
    _, year = make()
    for account in db_session.query(Account).filter(Account.fiscal_year_id == year.id):
        assert account.account_type == account_type_for_number(account.account_number), account.account_number
