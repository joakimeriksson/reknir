"""Customer and supplier invoices: cancelling, deleting and paying."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.account import Account, AccountType
from app.models.company import AccountingBasis, PaymentType
from app.models.compliance import PeriodLock
from app.models.customer import Customer, Supplier
from app.models.default_account import DefaultAccount, DefaultAccountType
from app.models.verification import TransactionLine, Verification
from app.services import invoice_service, invoicing_service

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


# ---------------------------------------------------------------------------
# an account that is needed is missing
# ---------------------------------------------------------------------------

ACCRUAL, CASH = AccountingBasis.ACCRUAL, AccountingBasis.CASH
VAT_ACCOUNTS = [
    ("invoices", 25, DefaultAccountType.VAT_OUTGOING_25, 2611, "Utgående moms 25%"),
    ("invoices", 12, DefaultAccountType.VAT_OUTGOING_12, 2621, "Utgående moms 12%"),
    ("invoices", 6, DefaultAccountType.VAT_OUTGOING_6, 2631, "Utgående moms 6%"),
    ("supplier-invoices", 25, DefaultAccountType.VAT_INCOMING_25, 2640, "Ingående moms 25%"),
]


def not_chosen(b, kind):
    b.db.query(DefaultAccount).filter_by(company_id=b.company.id, account_type=kind).delete()
    b.db.commit()


def not_in_the_chart(b, number):
    """The default account was chosen in another year, whose chart has it. This year's has not."""
    from app.models.fiscal_year import FiscalYear

    day = date(TODAY.year - 1, 1, 1)
    other = FiscalYear(
        company_id=b.company.id, year=day.year, label=str(day.year), start_date=day, end_date=date(day.year, 12, 31)
    )
    b.db.add(other)
    b.db.flush()
    b.db.query(Account).filter_by(fiscal_year_id=b.year.id, account_number=number).update({"fiscal_year_id": other.id})
    b.db.commit()


def refused(b, basis, kind, invoice) -> str:
    """The message when the invoice is booked: when it is issued, or with the cash method when it is paid."""
    before = len(b.verifications())
    if basis == ACCRUAL:
        step = "send" if kind == "invoices" else "register"
        message = b.call("POST", f"{kind}/{invoice['id']}/{step}", expect=400)["detail"]
    else:
        message = b.pay(kind, invoice, expect=400)["detail"]
    b.db.rollback()
    after = b.call("GET", f"{kind}/{invoice['id']}")
    assert (after["status"], after["payment_status"]) == (invoice["status"], "unpaid")
    assert len(b.verifications()) == before
    assert b.balances() == {}
    return message


def ready(b, basis, kind, **line):
    return b.draft(kind, **line) if basis == ACCRUAL else b.issued(kind, **line)


@pytest.mark.parametrize("basis", [ACCRUAL, CASH])
@pytest.mark.parametrize(("kind", "rate", "default", "number", "label"), VAT_ACCOUNTS)
def test_nothing_is_booked_without_a_vat_account(books, basis, kind, rate, default, number, label):
    b = books(basis)
    not_chosen(b, default)
    message = refused(b, basis, kind, ready(b, basis, kind, vat_rate=rate))
    assert f"Standardkonto för {label} är inte valt" in message


@pytest.mark.parametrize("basis", [ACCRUAL, CASH])
@pytest.mark.parametrize(("kind", "rate", "default", "number", "label"), VAT_ACCOUNTS)
def test_a_chosen_vat_account_that_the_year_lacks_is_not_added(books, basis, kind, rate, default, number, label):
    b = books(basis)
    not_in_the_chart(b, number)
    message = refused(b, basis, kind, ready(b, basis, kind, vat_rate=rate))
    assert f"Konto {number} är standardkonto för {label}" in message
    assert f"kontoplanen för {b.year.label}" in message
    assert b.account_id(number) is None


@pytest.mark.parametrize(("kind", "number"), [("invoices", 1510), ("supplier-invoices", 2440)])
def test_the_same_goes_for_receivables_and_payables(books, kind, number):
    b = books()
    not_in_the_chart(b, number)
    assert f"Konto {number}" in refused(b, ACCRUAL, kind, b.draft(kind))


def test_the_invoice_is_booked_when_the_account_is_in_place(books):
    b = books()
    invoice = b.draft("invoices", vat_rate=12)
    not_chosen(b, DefaultAccountType.VAT_OUTGOING_12)
    refused(b, ACCRUAL, "invoices", invoice)
    body = {
        "company_id": b.company.id,
        "account_type": DefaultAccountType.VAT_OUTGOING_12,
        "account_id": b.account_id(2621),
    }
    b.call("POST", "default-accounts/", body, expect=201)
    b.call("POST", f"invoices/{invoice['id']}/send")
    assert b.balances() == {1510: 1120, 3002: -1000, 2621: -120}


def test_a_sale_without_vat_needs_no_vat_account(books):
    b = books()
    for kind in (DefaultAccountType.VAT_OUTGOING_25, DefaultAccountType.VAT_OUTGOING_12):
        not_chosen(b, kind)
    b.issued("invoices", vat_rate=0)
    assert b.balances() == {1510: 1000, 3106: -1000}


def test_a_vat_rate_that_does_not_exist_is_refused(books):
    b = books()
    assert "25, 12, 6 eller 0 %, inte 10 %" in refused(b, ACCRUAL, "invoices", b.draft("invoices", vat_rate=10))


def test_no_pdf_is_left_when_the_booking_is_refused(books, tmp_path):
    b = books()
    not_chosen(b, DefaultAccountType.VAT_OUTGOING_25)
    refused(b, ACCRUAL, "invoices", b.draft("invoices"))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("kind", KINDS)
def test_an_invoice_that_does_not_balance_is_refused(books, db_session, kind):
    """Whatever the reason is. Here the total is not the sum of the lines."""
    b = books()
    invoice = b.draft(kind)
    model = invoice_service.Invoice if kind == "invoices" else invoice_service.SupplierInvoice
    db_session.query(model).filter_by(id=invoice["id"]).update({"total_amount": 1300})
    db_session.commit()
    assert "går inte ihop" in refused(b, ACCRUAL, kind, invoice)


@pytest.mark.parametrize("basis", [ACCRUAL, CASH])
def test_rounding_when_only_an_asset_is_bought(books, basis):
    """Three equal lines: every line is rounded, and the öre that is left goes on the asset."""
    b = books(basis)
    line = {"description": "Dator", "unit_price": 33.33, "vat_rate": 25}
    asset = Account(
        company_id=b.company.id,
        fiscal_year_id=b.year.id,
        account_number=1250,
        name="Datorer",
        account_type=AccountType.ASSET,
    )
    b.db.add(asset)
    b.db.commit()
    body = {
        "company_id": b.company.id,
        "supplier_id": b.supplier_id,
        "supplier_invoice_number": "D1",
        "invoice_date": TODAY.isoformat(),
        "due_date": TODAY.isoformat(),
        "supplier_invoice_lines": [line | {"account_id": asset.id}] * 3,
    }
    invoice = b.call("POST", "supplier-invoices/", body, expect=201)
    b.call("POST", f"supplier-invoices/{invoice['id']}/register")
    for amount in (10.01, 33.34, None):
        b.pay("supplier-invoices", invoice, amount)
    total = Decimal(str(invoice["total_amount"])).quantize(Decimal("0.01"))
    balances = b.balances()
    assert set(balances) == {1930, 1250, 2640}
    assert balances[1930] == -total
