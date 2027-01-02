"""The receipt of an expense and the files of a supplier invoice are also on the verification, and stay there once the
period is locked."""

from datetime import date
from io import BytesIO

import pytest

from app.models.account import Account, AccountType
from app.models.company import AccountingBasis, CompanyForm
from app.models.compliance import PeriodLock
from tests.routers.test_invoices import TODAY, books, uploads  # noqa: F401

ACCRUAL, CASH = AccountingBasis.ACCRUAL, AccountingBasis.CASH


def upload(b, name) -> int:
    files = {"file": (name, BytesIO(b"%PDF-1.4 " + name.encode()), "application/pdf")}
    response = b.client.post(f"/api/attachments/?company_id={b.company.id}", files=files, headers=b.headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def attach(b, owner, name) -> int:
    attachment_id = upload(b, name)
    b.call("POST", f"{owner}/attachments", {"attachment_id": attachment_id, "role": "receipt"}, expect=201)
    return attachment_id


def files(b, owner) -> list[str]:
    return sorted(link["original_filename"] for link in b.call("GET", f"{owner}/attachments"))


def approved_expense(b) -> str:
    body = {
        "company_id": b.company.id,
        "employee_name": "Anna",
        "expense_date": TODAY.isoformat(),
        "description": "Taxi",
        "amount": 125,
        "vat_amount": 25,
        "expense_account_id": b.account_id(6570),
        "vat_account_id": b.account_id(2640),
    }
    expense = b.call("POST", "expenses/", body, expect=201)
    b.call("POST", f"expenses/{expense['id']}/submit")
    b.call("POST", f"expenses/{expense['id']}/approve")
    return f"expenses/{expense['id']}"


def booked(b, expense) -> str:
    """Book the expense as the page does. Returns its verification."""
    payable = b.account_id(2890)
    if payable is None:
        account = Account(
            company_id=b.company.id,
            fiscal_year_id=b.year.id,
            account_number=2890,
            name="Övriga kortfristiga skulder",
            account_type=AccountType.EQUITY_LIABILITY,
        )
        b.db.add(account)
        b.db.commit()
        payable = account.id
    done = b.call("POST", f"{expense}/book?employee_payable_account_id={payable}")
    return f"verifications/{done['verification_id']}"


def test_the_receipts_of_an_expense_follow_when_it_is_booked(books):  # noqa: F811
    b = books()
    expense = approved_expense(b)
    attach(b, expense, "taxi.pdf")
    attach(b, expense, "kortkvitto.pdf")
    verification = booked(b, expense)
    assert files(b, verification) == files(b, expense) == ["kortkvitto.pdf", "taxi.pdf"]


def test_a_receipt_that_comes_after_the_booking_follows_too(books):  # noqa: F811
    b = books()
    expense = approved_expense(b)
    verification = booked(b, expense)
    assert files(b, verification) == []
    attach(b, expense, "taxi.pdf")
    assert files(b, verification) == ["taxi.pdf"]


def test_a_receipt_that_is_removed_from_the_expense_stays_on_the_verification(books):  # noqa: F811
    b = books()
    expense = approved_expense(b)
    receipt = attach(b, expense, "taxi.pdf")
    verification = booked(b, expense)

    b.call("DELETE", f"{expense}/attachments/{receipt}", expect=204)
    assert (files(b, expense), files(b, verification)) == ([], ["taxi.pdf"])

    # and can be put back, without being there twice
    b.call("POST", f"{expense}/attachments", {"attachment_id": receipt}, expect=201)
    assert files(b, expense) == files(b, verification) == ["taxi.pdf"]


@pytest.mark.parametrize("basis", [ACCRUAL, CASH])
def test_a_file_added_to_a_booked_supplier_invoice_follows(books, basis):  # noqa: F811
    """Faktureringsmetoden has it on the invoice's verification, kontantmetoden on every payment's."""
    b = books(basis)
    invoice = b.issued("supplier-invoices")
    owner = f"supplier-invoices/{invoice['id']}"
    attach(b, owner, "faktura.pdf")
    b.pay("supplier-invoices", invoice, 500)
    b.pay("supplier-invoices", invoice)
    attach(b, owner, "följesedel.pdf")

    found = [files(b, f"verifications/{v.id}") for v in b.verifications()]
    both = ["faktura.pdf", "följesedel.pdf"]
    assert found == ([both, [], []] if basis == ACCRUAL else [both, both])


def test_a_file_on_a_supplier_invoice_that_is_not_booked_is_only_there(books):  # noqa: F811
    b = books()
    owner = f"supplier-invoices/{b.draft('supplier-invoices')['id']}"
    attach(b, owner, "faktura.pdf")
    assert files(b, owner) == ["faktura.pdf"]
    assert b.verifications() == []


def test_a_file_can_be_linked_to_a_supplier_invoice_again(books):  # noqa: F811
    """As when the button is clicked twice: the answer is the same link, and the file is there once."""
    b = books()
    owner = f"supplier-invoices/{b.issued('supplier-invoices')['id']}"
    link = {"attachment_id": upload(b, "faktura.pdf"), "role": "original"}
    first = b.call("POST", f"{owner}/attachments", link, expect=201)
    assert b.call("POST", f"{owner}/attachments", link, expect=201) == first
    assert files(b, owner) == files(b, f"verifications/{b.verifications()[0].id}") == ["faktura.pdf"]


def test_unpaid_invoices_booked_in_the_year_end_closing_have_their_files(books):  # noqa: F811
    """Kontantmetoden: our own PDF on a customer invoice, the supplier's file on the other."""
    b = books(CASH)
    last = TODAY.year - 1
    b.company.company_form = CompanyForm.LIMITED_COMPANY
    b.year.year, b.year.label = last, str(last)
    b.year.start_date, b.year.end_date = date(last, 1, 1), date(last, 12, 31)
    b.db.commit()
    day = date(last, 12, 10)
    sale, purchase = b.issued("invoices", day=day), b.issued("supplier-invoices", day=day)
    attach(b, f"supplier-invoices/{purchase['id']}", "faktura.pdf")

    b.call("POST", f"fiscal-years/{b.year.id}/closing/start")
    b.call("POST", f"fiscal-years/{b.year.id}/closing/cash-method-cutoff")

    own_pdf = files(b, f"invoices/{sale['id']}")
    assert len(own_pdf) == 1
    assert [files(b, f"verifications/{v.id}") for v in b.verifications()] == [own_pdf, ["faktura.pdf"]]


# ---------------------------------------------------------------------------
# removing
# ---------------------------------------------------------------------------


def lock(b, through=TODAY) -> None:
    b.db.add(PeriodLock(company_id=b.company.id, locked_through=through))
    b.db.commit()


def refused(b, owner) -> list[str | None]:
    return [link["removal_refused"] for link in b.call("GET", f"{owner}/attachments")]


def assert_stays(b, owner, attachment_id, why) -> None:
    before = files(b, owner)
    assert all(why in text for text in refused(b, owner))
    assert why in b.call("DELETE", f"{owner}/attachments/{attachment_id}", expect=403)["detail"]
    assert files(b, owner) == before


def test_underlag_stays_in_a_locked_period(books):  # noqa: F811
    b = books()
    expense = approved_expense(b)
    receipt = attach(b, expense, "taxi.pdf")
    verification = booked(b, expense)
    assert refused(b, expense) == refused(b, verification) == [None]

    lock(b)
    for owner in (expense, verification):
        assert_stays(b, owner, receipt, f"låst till och med {TODAY}")

    # what comes late can still be added
    attach(b, expense, "rätt kvitto.pdf")
    assert files(b, verification) == ["rätt kvitto.pdf", "taxi.pdf"]

    # an administrator has moved the lock back
    lock(b, date(TODAY.year - 1, 12, 31))
    assert refused(b, verification) == [None, None]
    for owner in (expense, verification):
        b.call("DELETE", f"{owner}/attachments/{receipt}", expect=204)
        assert files(b, owner) == ["rätt kvitto.pdf"]


@pytest.mark.parametrize("kind", ["invoices", "supplier-invoices"])
@pytest.mark.parametrize("basis", [ACCRUAL, CASH])
def test_the_files_of_an_invoice_stay_when_what_books_it_is_locked(books, kind, basis):  # noqa: F811
    """Kontantmetoden books it when it is paid, so until then there is nothing to protect."""
    b = books(basis)
    invoice = b.issued(kind)
    owner = f"{kind}/{invoice['id']}"
    if basis == CASH:
        lock(b)
        b.call("DELETE", f"{owner}/attachments/{attach(b, owner, 'fel fil.pdf')}", expect=204)
        lock(b, date(TODAY.year - 1, 12, 31))
        b.pay(kind, invoice)
    extra = attach(b, owner, "avtal.pdf")
    lock(b)
    b.call("DELETE", f"{owner}/attachments/{extra}", expect=403)
    assert "avtal.pdf" in files(b, owner)


def test_a_receipt_that_is_not_booked_can_be_removed_in_a_locked_period(books):  # noqa: F811
    b = books()
    expense = approved_expense(b)
    receipt = attach(b, expense, "taxi.pdf")
    lock(b)
    assert refused(b, expense) == [None]
    b.call("DELETE", f"{expense}/attachments/{receipt}", expect=204)


def test_underlag_stays_in_a_closed_year(books):  # noqa: F811
    b = books()
    expense = approved_expense(b)
    receipt = attach(b, expense, "taxi.pdf")
    verification = booked(b, expense)
    b.year.is_closed = True
    b.db.commit()
    assert_stays(b, verification, receipt, "Räkenskapsåret är stängt")


def test_our_own_invoice_is_never_removed(books):  # noqa: F811
    b = books()
    invoice = b.issued("invoices")
    owner = f"invoices/{invoice['id']}"
    pdf = b.call("GET", f"{owner}/attachments")[0]["attachment_id"]
    for place in (owner, f"verifications/{invoice['invoice_verification_id']}"):
        assert_stays(b, place, pdf, "skickades till kunden")
