"""Customer and supplier invoices: cancelling, deleting and paying."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.company import AccountingBasis, PaymentType
from app.models.compliance import PeriodLock
from app.models.customer import Customer, Supplier
from app.models.verification import TransactionLine, Verification
from app.services import invoicing_service

TODAY = date.today()
KINDS = ("invoices", "supplier-invoices")


@pytest.fixture(autouse=True)
def uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(invoicing_service, "ATTACHMENTS_DIR", tmp_path)


class Books:
    """A company with the BAS chart for this year, and its invoices through the API."""

    def __init__(self, client, db, company, year, headers):
        self.client, self.db, self.company, self.year, self.headers = client, db, company, year, headers
        customer = Customer(company_id=company.id, name="Kund AB")
        supplier = Supplier(company_id=company.id, name="Leverantör AB")
        db.add_all([customer, supplier])
        db.commit()
        self.customer_id, self.supplier_id = customer.id, supplier.id
        self.supplier_numbers = 0

    def call(self, method, path, body=None, expect=200):
        response = self.client.request(method, f"/api/{path}", json=body, headers=self.headers)
        assert response.status_code == expect, response.text
        return response.json() if response.content else None

    def account_id(self, number):
        return self.db.query(Account.id).filter_by(fiscal_year_id=self.year.id, account_number=number).scalar()

    def draft(self, kind, net=1000, vat_rate=25, day=TODAY):
        line = {"description": "Vara", "unit_price": net, "vat_rate": vat_rate}
        body = {"company_id": self.company.id, "invoice_date": day.isoformat(), "due_date": day.isoformat()}
        if kind == "invoices":
            body |= {"customer_id": self.customer_id, "invoice_lines": [line]}
        else:
            self.supplier_numbers += 1
            number = f"L{self.supplier_numbers}"
            body |= {
                "supplier_id": self.supplier_id,
                "supplier_invoice_number": number,
                "supplier_invoice_lines": [line],
            }
        return self.call("POST", f"{kind}/", body, expect=201)

    def issued(self, kind, **line):
        invoice = self.draft(kind, **line)
        return self.call("POST", f"{kind}/{invoice['id']}/{'send' if kind == 'invoices' else 'register'}")

    def pay(self, kind, invoice, amount=None, expect=200):
        body = {"paid_date": TODAY.isoformat(), "bank_account_id": self.account_id(1930)}
        if amount is not None:
            body["paid_amount"] = amount
        return self.call("POST", f"{kind}/{invoice['id']}/mark-paid", body, expect)

    def verifications(self):
        self.db.expire_all()
        verifications = self.db.query(Verification).order_by(Verification.id).all()
        for v in verifications:
            assert sum(line.debit - line.credit for line in v.transaction_lines) == 0
        return verifications

    def balances(self) -> dict[int, Decimal]:
        """Debit minus credit per account, without those that are zero."""
        self.verifications()
        totals = defaultdict(Decimal)
        for line in self.db.query(TransactionLine).all():
            totals[line.account.account_number] += line.debit - line.credit
        for number, total in totals.items():
            stored = self.db.query(Account).filter_by(fiscal_year_id=self.year.id, account_number=number).one()
            assert stored.current_balance == total
        return {number: total for number, total in totals.items() if total}


@pytest.fixture
def books(client, db_session, factory, test_user, auth_headers):
    def make(basis=AccountingBasis.ACCRUAL) -> Books:
        company = factory.create_company(
            user=test_user, payment_type=PaymentType.BANKGIRO, bankgiro_number="123-4567", accounting_basis=basis
        )
        year = factory.create_fiscal_year(company, year=TODAY.year)
        url = f"/api/companies/{company.id}/seed-bas?fiscal_year_id={year.id}"
        assert client.post(url, headers=auth_headers).status_code in (200, 201)
        return Books(client, db_session, company, year, auth_headers)

    return make


# ---------------------------------------------------------------------------
# cancelling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_cancelling_a_booked_invoice_reverses_its_verification(books, kind):
    b = books()
    invoice = b.issued(kind)
    assert b.balances()

    cancelled = b.call("POST", f"{kind}/{invoice['id']}/cancel")

    assert cancelled["status"] == "cancelled"
    booked, reversal = b.verifications()
    assert reversal.reverses_verification_id == booked.id == invoice["invoice_verification_id"]
    assert booked.reversed_by_verification_id == reversal.id
    assert reversal.transaction_date == TODAY
    assert b.balances() == {}


def test_a_cancelled_invoice_leaves_the_vat_report(books):
    b = books()
    b.call("POST", f"invoices/{b.issued('invoices')['id']}/cancel")

    url = f"reports/vat-report?company_id={b.company.id}&start_date={b.year.start_date}&end_date={b.year.end_date}"
    assert b.call("GET", url)["net_vat"] == 0


@pytest.mark.parametrize("kind", KINDS)
def test_cancelling_in_a_locked_period_is_corrected_today(books, db_session, kind):
    b = books()
    if TODAY == b.year.start_date:
        pytest.skip("no earlier day in the year")
    invoice = b.issued(kind, day=b.year.start_date)
    db_session.add(PeriodLock(company_id=b.company.id, locked_through=TODAY - timedelta(days=1)))
    db_session.commit()

    b.call("POST", f"{kind}/{invoice['id']}/cancel")

    booked, reversal = b.verifications()
    assert (booked.transaction_date, reversal.transaction_date) == (b.year.start_date, TODAY)
    assert b.balances() == {}


@pytest.mark.parametrize("kind", KINDS)
def test_nothing_is_cancelled_when_the_correction_cannot_be_booked(books, db_session, kind):
    b = books()
    invoice = b.issued(kind)
    db_session.add(PeriodLock(company_id=b.company.id, locked_through=TODAY))
    db_session.commit()

    b.call("POST", f"{kind}/{invoice['id']}/cancel", expect=403)

    db_session.rollback()
    assert b.call("GET", f"{kind}/{invoice['id']}")["status"] == "issued"
    assert len(b.verifications()) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_an_invoice_that_is_already_corrected_by_hand_is_not_corrected_twice(books, kind):
    b = books()
    invoice = b.issued(kind)
    b.call("POST", f"verifications/{invoice['invoice_verification_id']}/reverse", expect=201)

    assert b.call("POST", f"{kind}/{invoice['id']}/cancel")["status"] == "cancelled"
    assert len(b.verifications()) == 2
    assert b.balances() == {}


@pytest.mark.parametrize("kind", KINDS)
def test_nothing_is_booked_when_an_invoice_without_a_verification_is_cancelled(books, kind):
    b = books(AccountingBasis.CASH)
    for invoice in (b.draft(kind), b.issued(kind)):
        assert b.call("POST", f"{kind}/{invoice['id']}/cancel")["status"] == "cancelled"
    assert b.verifications() == []


@pytest.mark.parametrize("kind", KINDS)
def test_a_paid_or_cancelled_invoice_cannot_be_cancelled(books, kind):
    b = books()
    invoice = b.issued(kind)
    b.pay(kind, invoice, 500)
    b.call("POST", f"{kind}/{invoice['id']}/cancel", expect=400)

    invoice = b.issued(kind)
    b.call("POST", f"{kind}/{invoice['id']}/cancel")
    b.call("POST", f"{kind}/{invoice['id']}/cancel", expect=400)


# ---------------------------------------------------------------------------
# deleting
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_only_a_draft_can_be_deleted(books, kind):
    b = books()
    issued, cancelled, draft = b.issued(kind), b.issued(kind), b.draft(kind)
    b.call("POST", f"{kind}/{cancelled['id']}/cancel")

    b.call("DELETE", f"{kind}/{draft['id']}", expect=204)
    for invoice in (issued, cancelled):
        b.call("DELETE", f"{kind}/{invoice['id']}", expect=403)
        assert b.call("GET", f"{kind}/{invoice['id']}")["id"] == invoice["id"]


def test_the_number_of_a_cancelled_invoice_is_not_used_again(books):
    b = books()
    invoice = b.issued("invoices")
    b.call("POST", f"invoices/{invoice['id']}/cancel")
    b.call("DELETE", f"invoices/{invoice['id']}", expect=403)

    assert b.draft("invoices")["invoice_number"] == invoice["invoice_number"] + 1


# ---------------------------------------------------------------------------
# paying
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("amount", [0, -500, 0.001])
def test_a_payment_must_be_more_than_zero(books, kind, amount):
    b = books()
    invoice = b.issued(kind)
    assert "större än noll" in b.pay(kind, invoice, amount, expect=400)["detail"]
    assert b.call("GET", f"{kind}/{invoice['id']}")["payment_status"] == "unpaid"
    assert len(b.verifications()) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_a_payment_without_an_amount_is_the_whole_rest(books, kind):
    b = books()
    invoice = b.issued(kind)
    assert b.pay(kind, invoice, 500)["payment_status"] == "partially_paid"
    paid = b.pay(kind, invoice)
    assert (paid["payment_status"], float(paid["paid_amount"])) == ("paid", 1250)
    assert b.balances()[1930] == (1250 if kind == "invoices" else -1250)
    assert not {1510, 2440, 2420, 1680} & set(b.balances())


# The invoice is 100 kr, 80 plus 20 in VAT, and 300 is paid: 200 too much
OVERPAID = {
    ("invoices", AccountingBasis.ACCRUAL): {1930: 300, 2420: -200, 3001: -80, 2611: -20},
    ("invoices", AccountingBasis.CASH): {1930: 300, 2420: -200, 3001: -80, 2611: -20},
    ("supplier-invoices", AccountingBasis.ACCRUAL): {1930: -300, 1680: 200, 6570: 80, 2640: 20},
    ("supplier-invoices", AccountingBasis.CASH): {1930: -300, 1680: 200, 6570: 80, 2640: 20},
}


@pytest.mark.parametrize(("kind", "basis"), OVERPAID)
def test_what_is_paid_too_much_is_kept_apart(books, kind, basis):
    b = books(basis)
    invoice = b.issued(kind, net=80)

    paid = b.pay(kind, invoice, 300)

    assert (paid["payment_status"], float(paid["paid_amount"])) == ("paid", 300)
    assert b.balances() == OVERPAID[kind, basis]


@pytest.mark.parametrize(("kind", "basis"), OVERPAID)
def test_too_much_after_a_part_payment(books, kind, basis):
    b = books(basis)
    invoice = b.issued(kind, net=80)
    b.pay(kind, invoice, 40)
    b.pay(kind, invoice, 260)
    assert b.balances() == OVERPAID[kind, basis]


def test_an_amount_with_a_rounding_error_settles_the_invoice(books):
    """A web page that subtracts 500.10 from 1250.30 sends 750.1999999999999."""
    b = books()
    invoice = b.issued("invoices", net=1000.24)
    assert float(invoice["total_amount"]) == 1250.30
    b.pay("invoices", invoice, 500.10)
    assert b.pay("invoices", invoice, 1250.30 - 500.10)["payment_status"] == "paid"
    assert 1510 not in b.balances()
