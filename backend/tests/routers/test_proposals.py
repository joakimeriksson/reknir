"""Proposals: an AI suggests, a person approves, and only then is something booked."""

import io
import itertools
import json
from datetime import date

import pytest
from fastapi import HTTPException

from app.models.account import Account
from app.models.attachment import Attachment, AttachmentLink
from app.models.company import AccountingBasis, Company, CompanyForm, PaymentType
from app.models.compliance import AuditLog, PeriodLock
from app.models.customer import Customer, Supplier
from app.models.expense import Expense
from app.models.invoice import Invoice, SupplierInvoice
from app.models.proposal import Proposal
from app.models.user import CompanyUser, User
from app.models.verification import TransactionLine, Verification
from app.services import attachment_service, invoicing_service, proposal_service
from app.services.auth_service import generate_api_key, hash_api_key
from tests.conftest import TestingSessionLocal

PURCHASE_LOCK = date(2025, 6, 30)
REASON = "Köpt till verksamheten, betalt med företagskortet."


@pytest.fixture(autouse=True)
def uploads(tmp_path, monkeypatch):
    for module in (attachment_service, invoicing_service):
        monkeypatch.setattr(module, "ATTACHMENTS_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def make(client, db_session, factory, test_user, auth_headers):
    """A company with the BAS chart. AB, momsregistrerat and faktureringsmetoden unless told otherwise."""
    numbers = itertools.count(1111111111)

    def company(registered=True, basis=AccountingBasis.ACCRUAL, form=CompanyForm.LIMITED_COMPANY) -> Company:
        company = factory.create_company(
            org_number=str(next(numbers)),
            user=test_user,
            is_vat_registered=registered,
            accounting_basis=basis,
            company_form=form,
            payment_type=PaymentType.BANKGIRO,
            bankgiro_number="123-4567",
        )
        year = factory.create_fiscal_year(company, year=2025)
        url = f"/api/companies/{company.id}/seed-bas?fiscal_year_id={year.id}"
        assert client.post(url, headers=auth_headers).status_code in (200, 201)
        return company

    return company


@pytest.fixture
def claude(db_session):
    """Headers of an API key for a company."""

    def key(company, level="propose") -> dict:
        api_key = generate_api_key()
        user = User(
            email=f"{api_key[-12:]}@service.local",
            hashed_password="x",
            full_name="Claude",
            is_service_account=True,
            api_key_hash=hash_api_key(api_key),
            access_level=level,
        )
        user.company_access = [CompanyUser(company_id=company.id)]
        db_session.add(user)
        db_session.commit()
        return {"Authorization": f"Bearer {api_key}"}

    return key


class Desk:
    """The AI that proposes and the person who decides, at one company."""

    def __init__(self, client, company, ai, person):
        self.client, self.company_id, self.ai, self.person = client, company.id, ai, person

    def propose(self, kind, payload, *, documents=(), expect=201, headers=None, reason=REASON):
        body = {
            "company_id": self.company_id,
            "kind": kind,
            "payload": payload,
            "reason": reason,
            "attachment_ids": list(documents),
        }
        response = self.client.post("/api/proposals/", json=body, headers=headers or self.ai)
        assert response.status_code == expect, response.text
        return response.json() if expect < 300 else response.json()["detail"]

    def get(self, proposal, headers=None):
        response = self.client.get(f"/api/proposals/{proposal['id']}", headers=headers or self.person)
        assert response.status_code == 200, response.text
        return response.json()

    def act(self, proposal, action, body=None, expect=200, headers=None):
        url = f"/api/proposals/{proposal['id']}/{action}"
        response = self.client.post(url, json=body or {}, headers=headers or self.person)
        assert response.status_code == expect, response.text
        return response.json() if expect < 300 else response.json()["detail"]

    def approve(self, proposal, expect=200, headers=None):
        """As the page does it: with the preview that is shown now."""
        shown = self.get(proposal)["preview"]
        return self.act(proposal, "approve", {"fingerprint": shown["fingerprint"]}, expect, headers)

    def change(self, proposal, expect=200, headers=None, **body):
        response = self.client.patch(f"/api/proposals/{proposal['id']}", json=body, headers=headers or self.person)
        assert response.status_code == expect, response.text
        return response.json() if expect < 300 else response.json()["detail"]

    def upload(self, name="kvitto.png"):
        file = {"file": (name, io.BytesIO(b"\x89PNG"), "image/png")}
        response = self.client.post(f"/api/attachments/?company_id={self.company_id}", files=file, headers=self.person)
        assert response.status_code == 201, response.text
        return response.json()["id"]


@pytest.fixture
def desk(client, make, claude, auth_headers):
    def at(company=None, **settings) -> Desk:
        company = company or make(**settings)
        return Desk(client, company, claude(company), auth_headers)

    return at


def booking(*lines, when="2025-06-02", text="Rör och rem, Musikbutiken", **more):
    """Lines as (account, amount): positive is debit."""
    rows = [{"account_number": n, "debit": max(a, 0), "credit": max(-a, 0)} for n, a in lines]
    return {"transaction_date": when, "description": text, "lines": rows, **more}


PURCHASE = booking((5410, 400), (2640, 100), (1930, -500))


def supplier_invoice(**changes):
    row = {"description": "Notställ", "quantity": 6, "unit_price": 400, "vat_rate": 25, "account_number": 5410}
    return {
        "new_supplier": {"name": "Notställ & Ljud AB", "org_number": "559999-0000", "bankgiro_number": "123-4567"},
        "supplier_invoice_number": "10482",
        "invoice_date": "2025-06-02",
        "due_date": "2025-07-02",
        "lines": [row],
        "total_amount": 3000,
        **changes,
    }


def rows(step):
    return {(r["account_number"], r["debit"], r["credit"]) for r in step["lines"]}


def shown(proposal):
    """What each verification of a proposal has on it."""
    return [rows(step) for step in proposal["preview"]["steps"] if step["kind"] == "verification"]


def booked(db, company_id):
    """What is on each verification in the books."""
    db.expire_all()
    out = []
    for verification in db.query(Verification).filter_by(company_id=company_id).order_by(Verification.id):
        lines = db.query(TransactionLine).filter_by(verification_id=verification.id)
        out.append({(line.account.account_number, float(line.debit), float(line.credit)) for line in lines})
    return out


def problems(proposal):
    return " ".join(c["text"] for c in proposal["preview"]["checks"] if not c["ok"])


def everything(db):
    """Every row that a proposal could leave behind, to see that a trial does not."""
    db.expire_all()
    models = (Verification, TransactionLine, Account, Supplier, Customer, Invoice, SupplierInvoice, Expense)
    counts = {m.__tablename__: db.query(m).count() for m in (*models, AttachmentLink, Attachment)}
    counts["balances"] = {a.id: a.current_balance for a in db.query(Account)}
    counts["audit"] = db.query(AuditLog).filter(AuditLog.table_name != "proposals").count()
    return counts


# --- from proposal to verification -----------------------------------------------------------------------------------


def test_nothing_is_booked_until_a_person_approves(db_session, desk):
    d = desk()
    receipt = d.upload()
    before = everything(db_session)
    proposal = d.propose("verification", PURCHASE, documents=[receipt])
    assert everything(db_session) == before
    assert proposal["status"] == "pending" and proposal["created_by_name"] == "Claude"
    assert (proposal["title"], proposal["amount"]) == ("Rör och rem, Musikbutiken", 500)
    assert problems(proposal) == "" and proposal["verifications"] == []
    assert "record" not in proposal["preview"]["steps"][0]

    done = d.approve(proposal)
    assert booked(db_session, d.company_id) == shown(proposal) == [{(5410, 400, 0), (2640, 100, 0), (1930, 0, 500)}]
    assert (done["status"], done["decided_by_name"]) == ("approved", "Test User")
    assert done["verifications"] == [{"number": "A1", "fiscal_year": "2025"}]
    record = done["preview"]["steps"][0]["record"]
    link = db_session.query(AttachmentLink).one()
    assert (link.attachment_id, link.entity_type.value, link.entity_id) == (receipt, "verification", record["id"])
    log = " ".join(row.summary for row in db_session.query(AuditLog).filter_by(table_name="proposals"))
    assert "från Claude godkändes och bokfördes: A1" in log


def test_new_supplier_invoice_and_payment_in_one(db_session, desk):
    d = desk()
    before = everything(db_session)
    paid = {"payment_date": "2025-06-20", "account_number": 1930}
    proposal = d.propose("supplier_invoice", supplier_invoice(payment=paid), documents=[d.upload()])
    after = everything(db_session)
    assert {k: v for k, v in after.items() if k not in ("attachments", "audit")} == {
        k: v for k, v in before.items() if k not in ("attachments", "audit")
    }
    assert proposal["summary"] == "Ny leverantör, leverantörsfaktura, verifikation, betalning, verifikation"
    assert proposal["title"] == "Leverantörsfaktura: Notställ & Ljud AB" and proposal["amount"] == 3000
    assert "Nytt bankgiro: jämför 123-4567" in problems(proposal)

    done = d.approve(proposal)
    assert (
        booked(db_session, d.company_id)
        == shown(proposal)
        == [
            {(5410, 2400, 0), (2640, 600, 0), (2440, 0, 3000)},
            {(2440, 3000, 0), (1930, 0, 3000)},
        ]
    )
    invoice = db_session.query(SupplierInvoice).one()
    assert (invoice.supplier.name, invoice.payment_status.value) == ("Notställ & Ljud AB", "paid")
    links = {(link.entity_type.value, link.entity_id) for link in db_session.query(AttachmentLink)}
    assert links == {("supplier_invoice", invoice.id), ("verification", invoice.invoice_verification_id)}
    assert [s["record"]["type"] for s in done["preview"]["steps"] if "record" in s] == [
        "supplier",
        "supplier_invoice",
        "verification",
        "verification",
    ]


@pytest.mark.parametrize("form", [CompanyForm.LIMITED_COMPANY, CompanyForm.SOLE_TRADER])
@pytest.mark.parametrize("registered", [True, False])
@pytest.mark.parametrize("basis", [AccountingBasis.ACCRUAL, AccountingBasis.CASH])
def test_every_kind_is_booked_exactly_as_shown(db_session, desk, form, registered, basis):
    d = desk(form=form, registered=registered, basis=basis)
    vat = 25 if registered else 0
    owner = 2893 if form == CompanyForm.LIMITED_COMPANY else 2018
    made = []

    def through(kind, payload):
        proposal = d.propose(kind, payload)
        assert len(d.approve(proposal)["verifications"]) == len(shown(proposal))
        made.extend(shown(proposal))
        return shown(proposal)

    first = booking((5410, 400), (2640, 100), (1930, -500)) if registered else booking((5410, 500), (1930, -500))
    through("verification", first)
    invoice = supplier_invoice(payment={"payment_date": "2025-06-20"})
    cost = {(5410, 2400, 0), (2640, 600, 0)} if registered else {(5410, 3000, 0)}
    assert cost <= set().union(*through("supplier_invoice", invoice))
    row = {"description": "Lektion", "quantity": 1, "unit_price": 1000, "vat_rate": vat}
    row |= {} if registered else {"account_number": 3004}
    sold = {"new_customer": {"name": "Musikskolan"}, "invoice_date": "2025-06-03", "due_date": "2025-07-03"}
    through("customer_invoice", {**sold, "lines": [row]})
    invoice_id = db_session.query(Invoice).filter_by(company_id=d.company_id).one().id
    payment = {"invoice_kind": "customer", "invoice_id": invoice_id, "payment_date": "2025-06-30"}
    assert (1930, 1000 + 10 * vat, 0) in through("payment", payment)[0]
    outlay = {"employee_name": "Kim", "expense_date": "2025-06-04", "description": "Tågbiljett", "amount": 212}
    outlay |= {"vat_amount": 12, "expense_account_number": 5800, "payable_account_number": owner}
    assert (5800, 200 if registered else 212, 0) in through("expense", outlay)[0]
    wrong = db_session.query(Verification).filter_by(company_id=d.company_id).order_by(Verification.id).first()
    right = booking((6110, 500), (1930, -500))
    assert (
        len(
            through(
                "reversal", {"verification_id": wrong.id, "replacement": right} | {"transaction_date": "2025-06-05"}
            )
        )
        == 2
    )

    assert booked(db_session, d.company_id) == made
    for account in db_session.query(Account).filter_by(company_id=d.company_id):
        assert account.current_balance == sum(line.debit - line.credit for line in account.transaction_lines)
    if not registered:
        assert not any(2610 <= number <= 2649 for lines in made for number, _, _ in lines)


# --- purchases from other EU countries -------------------------------------------------------------------------------


def eu_boxes(client, company_id, headers):
    params = {"company_id": company_id, "start_date": "2025-01-01", "end_date": "2025-12-31"}
    report = client.get("/api/reports/vat-report", params=params, headers=headers)
    assert report.status_code == 200, report.text
    declaration = report.json()["declaration"]
    return {b["box"]: b["whole"] for b in declaration["boxes"]}, declaration["warnings"]


@pytest.mark.parametrize("basis", [AccountingBasis.ACCRUAL, AccountingBasis.CASH])
@pytest.mark.parametrize(
    ("vat_type", "account", "cost", "box"),
    [
        ("eu_goods", None, {(4515, 750, 0)}, "20"),
        ("eu_goods", 5410, {(5410, 750, 0), (4515, 750, 0), (4598, 0, 750)}, "20"),
        ("eu_services", None, {(4535, 750, 0)}, "21"),
    ],
)
def test_eu_purchase(client, db_session, desk, basis, vat_type, account, cost, box):
    d = desk(basis=basis)
    for number in (2614, 2645, 4515, 4535):  # as in a company from before they were in the chart
        db_session.query(Account).filter_by(company_id=d.company_id, account_number=number).delete()
    db_session.commit()
    row = {"description": "Rör, rem", "quantity": 1, "unit_price": 750, "vat_rate": 25, "account_number": account}
    invoice = supplier_invoice(vat_type=vat_type, lines=[row], total_amount=750, payment={"payment_date": "2025-06-02"})
    proposal = d.propose("supplier_invoice", invoice)
    lines = set().union(*shown(proposal))
    assert cost | {(2645, 187.5, 0), (2614, 0, 187.5)} <= lines
    assert proposal["preview"]["vat"] == {
        "boxes": [
            {"box": box, "label": proposal["preview"]["vat"]["boxes"][0]["label"], "amount": 750},
            {"box": "30", "label": "utgående moms", "amount": 187.5},
            {"box": "48", "label": "ingående moms", "amount": 187.5},
        ],
        "to_pay": 0,
    }
    assert "läggs till i kontoplanen" in " ".join(proposal["preview"]["notes"])
    d.approve(proposal)
    boxes, warnings = eu_boxes(client, d.company_id, d.person)
    assert (boxes[box], boxes["30"], boxes["48"], boxes["49"]) == (750, 187, 187, 0) and warnings == []
    names = {a.account_number: a.name for a in db_session.query(Account).filter_by(company_id=d.company_id)}
    assert names[2645].startswith("Beräknad ingående moms")


def test_eu_purchase_without_vat_registration_or_rate(desk):
    row = {"description": "Rör", "quantity": 1, "unit_price": 750, "vat_rate": 25}
    invoice = supplier_invoice(vat_type="eu_services", lines=[row], total_amount=750)
    assert "momsregistrera sig" in desk(registered=False).propose("supplier_invoice", invoice, expect=400)
    invoice["lines"] = [{**row, "vat_rate": 0}]
    assert "Ange den svenska momssatsen" in desk().propose("supplier_invoice", invoice, expect=400)


def test_eu_goods_with_the_cash_method_paid_later(desk):
    d = desk(basis=AccountingBasis.CASH)
    row = {"description": "Rör", "quantity": 1, "unit_price": 750, "vat_rate": 25}
    invoice = supplier_invoice(vat_type="eu_goods", lines=[row], total_amount=750)
    proposal = d.propose("supplier_invoice", invoice)
    assert shown(proposal) == [] and "blir ingen verifikation nu" in " ".join(proposal["preview"]["notes"])
    assert "även med kontantmetoden" in problems(proposal)


def test_unpaid_eu_invoice_in_the_year_end_closing(client, db_session, desk):
    """With the cash method the closing books what is unpaid, and then the VAT of an EU purchase too."""
    from app.models.fiscal_year import FiscalYear
    from app.services import year_end_closing_service as closing

    d = desk(basis=AccountingBasis.CASH)
    row = {"description": "Rör", "quantity": 1, "unit_price": 750, "vat_rate": 25, "account_number": 5410}
    d.approve(d.propose("supplier_invoice", supplier_invoice(vat_type="eu_goods", lines=[row], total_amount=750)))
    company = db_session.get(Company, d.company_id)
    year = db_session.query(FiscalYear).filter_by(company_id=company.id).one()
    nets, vats = closing._invoice_lines(
        db_session, company, year, db_session.query(SupplierInvoice).one(), 1, customer=False, vat_is_cost=False
    )
    lines = closing._cutoff_lines(nets, vats, 750, 2440, customer=False)
    assert {(x.account_number, x.debit, x.credit) for x in lines} == {
        (5410, 750, 0),
        (4515, 750, 0),
        (4598, 0, 750),
        (2645, 187.5, 0),
        (2614, 0, 187.5),
        (2440, 0, 750),
    }


# --- what is refused, and what is pointed out ------------------------------------------------------------------------


def test_what_cannot_be_booked_is_refused_with_the_reason(db_session, desk):
    d = desk()

    def refused(kind, payload, expect=400, **more):
        detail = d.propose(kind, payload, expect=expect, **more)
        return detail if isinstance(detail, str) else " ".join(e["msg"] for e in detail)

    assert "inte i balans" in refused("verification", booking((5410, 400), (1930, -500)), 422)
    assert "Konto 5419 finns inte" in refused("verification", booking((5419, 500), (1930, -500)))
    assert "räkenskapsår för 2031" in refused("verification", {**PURCHASE, "transaction_date": "2031-01-01"})
    assert refused("verification", {**PURCHASE, "konto": 1}, 422)
    assert "id 99 finns inte" in refused("verification", PURCHASE, documents=[99])
    assert "Raderna blir 3 000,00 kr, men fakturan är på 2 400,00 kr" in refused(
        "supplier_invoice", supplier_invoice(total_amount=2400)
    )
    assert "före fakturadatum" in refused("supplier_invoice", supplier_invoice(due_date="2025-01-01"), 422)
    assert "id 99 finns inte" in refused(
        "payment", {"invoice_kind": "customer", "invoice_id": 99, "payment_date": "2025-06-02"}
    )
    assert "id 99 finns inte" in refused("reversal", {"verification_id": 99})
    row = {"description": "Notställ", "unit_price": 100, "vat_rate": 25}
    assert "Ange kostnadskonto" in refused("supplier_invoice", supplier_invoice(lines=[row], total_amount=125))
    sold = {"new_customer": {"name": "Skolan"}, "invoice_date": "2025-06-03", "due_date": "2025-07-03"}
    sold["lines"] = [{"description": "Kurs", "unit_price": 100, "vat_rate": 0}]
    assert "Ange intäktskonto" in refused("customer_invoice", sold)

    db_session.add(PeriodLock(company_id=d.company_id, locked_through=PURCHASE_LOCK))
    db_session.commit()
    assert "låst t.o.m. 2025-06-30" in refused("verification", PURCHASE)
    assert db_session.query(Proposal).count() == 0

    without_vat = desk(registered=False)
    assert "inte momsregistrerat" in without_vat.propose("verification", PURCHASE, expect=400)


def test_payment_limits(db_session, desk):
    d = desk()
    d.approve(d.propose("supplier_invoice", supplier_invoice()))
    pay = {"invoice_kind": "supplier", "invoice_id": db_session.query(SupplierInvoice).one().id}
    pay |= {"payment_date": "2025-06-30"}
    too_much = d.propose("payment", {**pay, "amount": 3001})
    warning = " ".join(c["text"] for c in too_much["preview"]["checks"] if not c["ok"])
    assert "återstår bara 3 000,00 kr" in warning and "1,00 kr som är för mycket" in warning and "1680" in warning
    d.act(too_much, "reject", {"note": "Fel belopp"})
    part = d.propose("payment", {**pay, "amount": 1000})
    assert "återstår 2 000,00 kr" in " ".join(part["preview"]["notes"])
    assert f"Förslag {part['id']} gäller redan" in d.propose("payment", pay, expect=400)
    d.approve(part)
    d.approve(d.propose("payment", pay))
    assert "redan betald" in d.propose("payment", pay, expect=400)


def test_duplicates(db_session, desk):
    d = desk()
    first = d.propose("supplier_invoice", supplier_invoice())
    again = d.propose("supplier_invoice", supplier_invoice(), expect=200)
    assert again["id"] == first["id"] and db_session.query(Proposal).count() == 1
    assert "gäller redan samma faktura" in d.propose("supplier_invoice", supplier_invoice(ocr_number="1"), expect=400)
    d.approve(first)

    supplier = db_session.query(Supplier).one()
    text = d.propose("supplier_invoice", supplier_invoice(ocr_number="1"), expect=400)
    assert f"finns redan i registret med id {supplier.id}" in text
    known = supplier_invoice(new_supplier=None, supplier_id=supplier.id)
    assert "Faktura 10482 från Notställ & Ljud AB finns redan" in d.propose("supplier_invoice", known, expect=400)

    d.approve(d.propose("verification", PURCHASE))
    near = d.propose("verification", {**PURCHASE, "transaction_date": "2025-06-04"})
    assert "Kan redan vara bokfört: A2 2025-06-02" in problems(near)
    later = d.propose("verification", {**PURCHASE, "transaction_date": "2025-06-20"})
    assert "bokfört" not in problems(later) and "Underlag saknas" in problems(later)


def test_two_invoices_from_the_same_new_supplier(db_session, desk):
    """Both are proposed before the supplier exists. The second one then uses the one that the first made."""
    d = desk()
    first = d.propose("supplier_invoice", supplier_invoice())
    other = {"name": "Notställ & Ljud AB", "bankgiro_number": "999-9999"}
    second = d.propose("supplier_invoice", supplier_invoice(supplier_invoice_number="10483", new_supplier=other))
    d.approve(first)
    now = d.get(second)
    assert "finns redan i registret och används" in " ".join(now["preview"]["notes"])
    assert "Bankgiro skiljer sig: 999-9999 i förslaget, 123-4567 i registret" in problems(now)
    d.approve(second)
    assert db_session.query(Supplier).count() == 1 and db_session.query(SupplierInvoice).count() == 2


def test_document_that_is_used_already(desk):
    d = desk()
    receipt = d.upload()
    d.approve(d.propose("verification", PURCHASE, documents=[receipt]))
    other = d.propose("verification", booking((6110, 80), (1930, -80)), documents=[receipt])
    assert "används redan av A1" in problems(other)


def test_wrong_vat_is_pointed_out(desk):
    d = desk()
    assert "mer än 25 %" in problems(d.propose("verification", booking((5410, 300), (2640, 200), (1930, -500))))
    without_base = booking((5410, 750), (1930, -750), (2645, 187.5), (2614, -187.5))
    assert "utan underlag i ruta 20–24" in problems(d.propose("verification", without_base))


# --- deciding --------------------------------------------------------------------------------------------------------


def test_approving_twice_books_once(db_session, desk):
    d = desk()
    proposal = d.propose("verification", PURCHASE)
    d.approve(proposal)
    seen = {"fingerprint": d.get(proposal)["preview"]["fingerprint"]}
    assert "redan godkänt" in d.act(proposal, "approve", seen, expect=409)
    assert "redan godkänt" in d.act(proposal, "reject", {"note": "nej"}, expect=409)
    assert "redan godkänt" in d.change(proposal, payload=PURCHASE, expect=409)
    assert len(booked(db_session, d.company_id)) == 1


def test_a_period_locked_after_the_proposal_stops_it(db_session, desk):
    d = desk()
    proposal = d.propose("supplier_invoice", supplier_invoice())
    seen = {"fingerprint": proposal["preview"]["fingerprint"]}
    db_session.add(PeriodLock(company_id=d.company_id, locked_through=PURCHASE_LOCK))
    db_session.commit()
    assert "låst" in d.get(proposal)["preview"]["problem"]
    assert "låst" in d.act(proposal, "approve", seen, expect=400)
    db_session.expire_all()
    assert db_session.query(Supplier).filter_by(company_id=d.company_id).count() == 0  # nor the steps before
    assert d.get(proposal)["status"] == "pending"


def test_only_what_was_seen_is_approved(db_session, desk):
    d = desk()
    proposal = d.propose("verification", PURCHASE)
    seen = {"fingerprint": proposal["preview"]["fingerprint"]}
    d.change(proposal, payload=booking((6110, 400), (2640, 100), (1930, -500)))
    assert "Läs igenom det igen" in d.act(proposal, "approve", seen, expect=409)
    assert booked(db_session, d.company_id) == []


def test_the_customer_the_texts_and_the_documents_are_part_of_what_was_seen(db_session, desk):
    """None of these change the accounts or the amounts."""
    d = desk()
    row = {"description": "Konsert", "quantity": 1, "unit_price": 8000, "vat_rate": 25}
    sold = {"invoice_date": "2025-06-02", "due_date": "2025-07-02", "lines": [row]}
    contacts = [Customer(company_id=d.company_id, name=name) for name in ("Kulturhuset", "Musikskolan")]
    db_session.add_all(contacts)
    db_session.commit()
    first, second = (contact.id for contact in contacts)
    receipt = d.upload()

    for change in (
        {"payload": {**sold, "customer_id": second}},
        {"payload": {**sold, "customer_id": first, "lines": [{**row, "description": "Festival"}]}},
        {"payload": {**sold, "customer_id": first, "message": "Tack för i fjol"}},
        {"attachment_ids": [receipt]},
    ):
        proposal = d.propose("customer_invoice", {**sold, "customer_id": first})
        seen = {"fingerprint": d.get(proposal)["preview"]["fingerprint"]}
        d.change(proposal, **change)
        assert "Läs igenom det igen" in d.act(proposal, "approve", seen, expect=409), change
        d.act(proposal, "reject", {"note": "nästa"})
    assert booked(db_session, d.company_id) == []


def test_a_duplicate_booked_meanwhile_has_to_be_seen_first(db_session, desk):
    d = desk()
    receipt = d.upload()
    proposal = d.propose("verification", PURCHASE, documents=[receipt])
    seen = {"fingerprint": proposal["preview"]["fingerprint"]}
    d.approve(d.propose("verification", booking((6110, 80), (1930, -80))))  # something else is no reason to stop
    assert d.get(proposal)["preview"]["fingerprint"] == seen["fingerprint"]
    d.approve(d.propose("verification", {**PURCHASE, "description": "Samma köp"}))
    assert "Läs igenom det igen" in d.act(proposal, "approve", seen, expect=409)
    # The next request has a session of its own. SQLite gives the ids that were rolled back once more
    db_session.expunge_all()
    assert "Kan redan vara bokfört: A2" in problems(d.get(proposal))
    d.approve(proposal)  # the person has seen it now, and decides
    assert len(booked(db_session, d.company_id)) == 3


@pytest.mark.parametrize("new_status", ["withdrawn", "rejected"])
def test_what_is_booked_stays_approved(db_session, desk, new_status):
    """Somebody closes the proposal while another is approving it."""
    d = desk()
    proposal = d.propose("verification", PURCHASE)
    with TestingSessionLocal() as other:
        waiting = other.get(Proposal, proposal["id"])
        assert waiting.status == "pending"
        d.approve(proposal)
        with pytest.raises(HTTPException, match="redan godkänt"):
            proposal_service.close(other, waiting, new_status, other.query(User).first(), "Fel")
    db_session.expire_all()
    assert d.get(proposal)["status"] == "approved"


def test_a_change_while_another_person_decides_or_changes(db_session, desk, monkeypatch):
    d = desk()
    try_out = proposal_service.try_out
    larger = booking((5410, 999), (1930, -999))

    def change_while(proposal, meanwhile):
        """``meanwhile`` happens when the change has been tried out, but is not saved."""

        def slow(*args, **kwargs):
            monkeypatch.setattr(proposal_service, "try_out", try_out)
            trial = try_out(*args, **kwargs)
            meanwhile()
            return trial

        with TestingSessionLocal() as other:
            mine = other.get(Proposal, proposal["id"])
            monkeypatch.setattr(proposal_service, "try_out", slow)
            with pytest.raises(HTTPException) as refused:
                proposal_service.update(other, mine, larger, None, other.query(User).first())
        db_session.expire_all()
        assert refused.value.status_code == 409
        return refused.value.detail

    proposal = d.propose("verification", PURCHASE)
    assert "redan godkänt" in change_while(proposal, lambda: d.approve(proposal))
    assert (5410, 400, 0) in shown(d.get(proposal))[0]

    proposal = d.propose("verification", booking((6110, 80), (1930, -80)))
    theirs = booking((6110, 90), (1930, -90))
    assert "ändrat förslaget" in change_while(proposal, lambda: d.change(proposal, payload=theirs))
    assert (6110, 90, 0) in shown(d.get(proposal))[0]


def test_a_person_changes_the_proposal(db_session, desk):
    d = desk()
    proposal = d.propose("supplier_invoice", supplier_invoice())
    unchanged = d.change(proposal, payload=proposal["payload"], attachment_ids=[])
    assert unchanged["edited_at"] is None and unchanged["original_payload"] is None
    receipt = d.upload()
    row = {**supplier_invoice()["lines"][0], "account_number": 6110}
    changed = d.change(proposal, payload=supplier_invoice(lines=[row]), attachment_ids=[receipt])
    assert changed["edited_by_name"] == "Test User" and changed["has_document"]
    assert changed["original_payload"]["lines"][0]["account_number"] == 5410
    assert (6110, 2400, 0) in shown(changed)[0]
    assert "inte i kontoplanen" not in problems(changed)
    assert "Konto 5419" in d.change(
        proposal, payload=supplier_invoice(lines=[{**row, "account_number": 5419}]), expect=400
    )
    d.approve(proposal)
    assert (6110, 2400, 0) in booked(db_session, d.company_id)[0]
    log = [json.loads(r.changes) for r in db_session.query(AuditLog).filter_by(table_name="proposals", action="update")]
    assert any("payload" in change for change in log)


def test_reject_tells_why_and_withdraw_is_for_the_one_who_proposed(desk):
    d = desk()
    proposal = d.propose("verification", PURCHASE)
    d.act(proposal, "reject", {"note": "Det var ett privat köp"})
    assert d.get(proposal, d.ai)["decision_note"] == "Det var ett privat köp"
    other = d.propose("verification", PURCHASE)  # not the same as one that waits, so a new one
    assert other["id"] != proposal["id"]
    d.act(other, "withdraw", expect=403)
    assert d.act(other, "withdraw", headers=d.ai)["status"] == "withdrawn"
    listed = d.client.get("/api/proposals/", params={"company_id": d.company_id}, headers=d.ai).json()
    assert listed["counts"] == {"pending": 0, "approved": 0, "rejected": 1, "withdrawn": 1}
    assert [p["id"] for p in listed["items"]] == [other["id"], proposal["id"]]


# --- who may do what -------------------------------------------------------------------------------------------------


def test_a_key_never_decides(db_session, desk, claude):
    d = desk()
    company = db_session.get(Company, d.company_id)
    proposal = d.propose("verification", PURCHASE)
    seen = {"fingerprint": proposal["preview"]["fingerprint"]}
    for level in ("read", "propose", "full"):
        key = claude(company, level)
        assert "aldrig av ett bot-konto" in d.act(proposal, "approve", seen, expect=403, headers=key)
        d.act(proposal, "reject", expect=403, headers=key)
        d.change(proposal, payload=PURCHASE, expect=403, headers=key)
    assert "får inte ändra något" in d.propose("verification", PURCHASE, expect=403, headers=claude(company, "read"))
    d.propose("verification", booking((6110, 80), (1930, -80)), headers=claude(company, "full"))
    assert booked(db_session, d.company_id) == []


def test_other_companies_are_out_of_reach(desk, make, claude, factory, client):
    d = desk()
    proposal = d.propose("verification", PURCHASE)
    outsider = claude(factory.create_company(name="Annat AB", org_number="999"))
    assert client.get(f"/api/proposals/{proposal['id']}", headers=outsider).status_code == 403
    d.act(proposal, "withdraw", expect=403, headers=outsider)
    d.propose("verification", PURCHASE, expect=403, headers=outsider)
    listing = client.get("/api/proposals/", params={"company_id": d.company_id}, headers=outsider)
    assert listing.status_code == 403
    other = desk()
    assert "finns inte i företaget" in d.propose("verification", PURCHASE, documents=[other.upload()], expect=400)
    invoice = other.propose("supplier_invoice", supplier_invoice())
    supplier = other.approve(invoice)["preview"]["steps"][0]["record"]["id"]
    stolen = supplier_invoice(new_supplier=None, supplier_id=supplier)
    assert "finns inte i företaget" in d.propose("supplier_invoice", stolen, expect=400)


# --- receipts --------------------------------------------------------------------------------------------------------


def test_a_receipt_in_a_waiting_proposal_is_kept(client, desk):
    d = desk()
    receipt = d.upload()
    proposal = d.propose("verification", PURCHASE, documents=[receipt])
    listed = client.get("/api/attachments/", params={"company_id": d.company_id}, headers=d.person).json()
    assert listed[0]["proposal_id"] == proposal["id"]
    refused = client.delete(f"/api/attachments/{receipt}", headers=d.person)
    assert refused.status_code == 409 and f"förslag {proposal['id']}" in refused.json()["detail"]
    d.act(proposal, "reject")
    assert client.delete(f"/api/attachments/{receipt}", headers=d.person).status_code == 204


def test_upload_link_works_once_without_login(client, db_session, desk, claude):
    d = desk()

    def new_link(headers, expect=201):
        response = client.post("/api/upload-links/", json={"company_id": d.company_id}, headers=headers)
        assert response.status_code == expect, response.text
        return f"/api/upload-links/{response.json().get('token')}"

    def upload(url, name="kvitto.jpg", content=b"\xff\xd8\xff\xe0"):
        return client.post(url, files={"file": (name, content, "image/jpeg")})

    link = new_link(d.ai)
    assert client.get(link).json()["company_name"] == "Factory Company AB"
    # what cannot be read is refused, and the link can be used again
    for wrong in [("virus.exe",), ("tom.jpg", b""), ("fel.pdf", b"<html>Not found</html>")]:
        assert upload(link, *wrong).status_code == 400, wrong
    done = upload(link)
    assert done.status_code == 201, done.text
    assert upload(link).status_code == client.get(link).status_code == 404
    proposal = d.propose("verification", PURCHASE, documents=[done.json()["attachment_id"]])
    assert proposal["documents"][0]["original_filename"] == "kvitto.jpg"
    assert db_session.query(Attachment).count() == 1

    from datetime import datetime, timedelta

    from app.models.proposal import UploadLink

    old = new_link(d.ai)
    db_session.query(UploadLink).filter(UploadLink.used_at.is_(None)).update(
        {"expires_at": datetime.utcnow() - timedelta(seconds=1)}
    )
    db_session.commit()
    assert upload(old).status_code == 404
    assert client.get("/api/upload-links/gissning").status_code == 404
    new_link(claude(db_session.get(Company, d.company_id), "read"), expect=403)
    assert client.post("/api/upload-links/", json={"company_id": d.company_id}).status_code == 401


def test_company_with_proposals_can_be_deleted(client, db_session, desk):
    d = desk()
    d.propose("verification", PURCHASE, documents=[d.upload()])
    client.post("/api/upload-links/", json={"company_id": d.company_id}, headers=d.ai)
    assert client.delete(f"/api/companies/{d.company_id}", headers=d.person).status_code == 204
    assert db_session.query(Proposal).count() == 0
