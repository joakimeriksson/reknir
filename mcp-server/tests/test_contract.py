"""Every tool against a real Reknir, over HTTP and with real API keys.

Run by docker-compose.test.yml. The books are made up here through the same REST API
as the web page uses, so a change in Reknir that breaks a tool shows up as a failure.
"""

import asyncio
import io
import json
import os
import subprocess
import sys
import time
from datetime import date, timedelta

import httpx2
import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from PIL import Image

REKNIR = os.environ.get("REKNIR_API_URL", "")
MCP = os.environ.get("MCP_URL", "")
pytestmark = pytest.mark.skipif(not MCP, reason="needs a running Reknir, see docker-compose.test.yml")

TODAY = date.today()
YEAR, LAST_YEAR = TODAY.year, TODAY.year - 1


def day(offset: int = 0) -> str:
    """A day near today that is still in this fiscal year."""
    return max(TODAY + timedelta(days=offset), date(YEAR, 1, 1)).isoformat()


# --- made-up books ---------------------------------------------------------------------------------------------------


def receipt_pdf(text: str) -> bytes:
    stream = f"BT /F1 24 Tf 40 700 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (i, body)
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start


class Books:
    """Reknir as its user works with it."""

    def __init__(self):
        self.http = httpx2.Client(base_url=REKNIR, timeout=30)
        for _ in range(120):
            try:
                self.http.get("/health")
                break
            except httpx2.HTTPError:
                time.sleep(0.5)
        user = {"email": "test@example.com", "password": "testtest1"}
        self.post("/api/auth/register", {**user, "full_name": "Test Person"})
        login = self.http.post("/api/auth/login", data={"username": user["email"], "password": user["password"]})
        self.http.headers["Authorization"] = f"Bearer {login.json()['access_token']}"

    def post(self, path, body=None, **kwargs):
        response = self.http.post(path, json=body, **kwargs)
        assert response.status_code < 300, f"{path}: {response.status_code} {response.text}"
        return response.json()

    def company(self, **settings) -> dict:
        company = self.post(
            "/api/companies/",
            {
                "fiscal_year_start": f"{YEAR}-01-01",
                "fiscal_year_end": f"{YEAR}-12-31",
                "payment_type": "bankgiro",
                "bankgiro_number": "123-4567",
                **settings,
            },
        )
        years = {y["year"]: y for y in self.http.get(f"/api/fiscal-years/?company_id={company['id']}").json()}
        for year in (LAST_YEAR, YEAR):
            if year not in years:
                dates = {"start_date": f"{year}-01-01", "end_date": f"{year}-12-31"}
                body = {"company_id": company["id"], "year": year, "label": str(year), **dates}
                years[year] = self.post("/api/fiscal-years/", body)
        company["years"], company["accounts"] = years, {}
        for year, row in years.items():
            params = {"company_id": company["id"], "fiscal_year_id": row["id"]}
            if not self.http.get("/api/accounts/", params=params).json():
                self.post(f"/api/companies/{company['id']}/seed-bas?fiscal_year_id={row['id']}")
            company["accounts"][year] = {
                a["account_number"]: a["id"] for a in self.http.get("/api/accounts/", params=params).json()
            }
        return company

    def book(self, company, when: str, text: str, *lines: tuple[int, float]) -> dict:
        """Lines as (account, amount): positive is debit, negative is credit."""
        year = int(when[:4])
        return self.post(
            "/api/verifications/",
            {
                "company_id": company["id"],
                "fiscal_year_id": company["years"][year]["id"],
                "transaction_date": when,
                "description": text,
                "transaction_lines": [
                    {
                        "account_id": company["accounts"][year][number],
                        "debit": max(amount, 0),
                        "credit": max(-amount, 0),
                    }
                    for number, amount in lines
                ],
            },
        )

    def upload(self, company, name: str, content: bytes, kind: str) -> dict:
        path = f"/api/attachments/?company_id={company['id']}"
        response = self.http.post(path, files={"file": (name, content, kind)})
        assert response.status_code == 201, response.text
        return response.json()

    def key(self, *companies, level="read") -> str:
        account = self.post("/api/auth/service-accounts", {"full_name": "Claude", "access_level": level})
        for company in companies:
            self.post(f"/api/auth/users/{account['id']}/companies/{company['id']}", {"role": "user"})
        return account["api_key"]


@pytest.fixture(scope="session")
def world():
    """An aktiebolag with VAT and faktureringsmetoden, and an enskild firma without VAT and with kontantmetoden."""
    books = Books()
    ab = books.company(
        name="Notställ & Ljud AB",
        org_number="556677-8899",
        company_form="limited_company",
        accounting_basis="accrual",
        vat_reporting_period="quarterly",
    )
    firm = books.company(
        name="Annas Musik",
        org_number="850312-1234",
        company_form="sole_trader",
        accounting_basis="cash",
        is_vat_registered=False,
    )

    # last year: sales with VAT
    sale = ((1930, 12500), (3001, -10000), (2611, -2500))
    books.book(ab, f"{LAST_YEAR}-11-15", "Försäljning november", *sale)
    # this year: the same shop twice, and one booking that was wrong and reversed
    for when, net in ((day(-2), 400), (day(-1), 800)):
        purchase = ((5410, net), (2640, net / 4), (1930, -net * 1.25))
        last = books.book(ab, when, "Musikbutiken, notställ", *purchase)
    wrong = books.book(ab, day(-1), "Musikbutiken, fel konto", (6110, 100), (1930, -100))
    books.post(f"/api/verifications/{wrong['id']}/reverse", {"transaction_date": day()})

    receipt = books.upload(ab, "kvitto-musikbutiken.pdf", receipt_pdf("Musikbutiken 1000 kr"), "application/pdf")
    books.post(f"/api/verifications/{last['id']}/attachments", {"attachment_id": receipt["id"]})
    photo = io.BytesIO()
    Image.new("RGB", (3000, 1500), "white").save(photo, "JPEG")
    unused = books.upload(ab, "foto.jpg", photo.getvalue(), "image/jpeg")

    supplier = books.post(
        "/api/suppliers/", {"company_id": ab["id"], "name": "Strängar AB", "bankgiro_number": "555-1234"}
    )
    invoice = books.post(
        "/api/supplier-invoices/",
        {
            "company_id": ab["id"],
            "supplier_id": supplier["id"],
            "supplier_invoice_number": "10482",
            "invoice_date": day(-1),
            "due_date": (TODAY + timedelta(days=30)).isoformat(),
            "supplier_invoice_lines": [
                {
                    "description": "Strängar",
                    "quantity": 2,
                    "unit_price": 100,
                    "vat_rate": 25,
                    "account_id": ab["accounts"][YEAR][5460],
                }
            ],
        },
    )
    books.post(f"/api/supplier-invoices/{invoice['id']}/register")

    customer = books.post("/api/customers/", {"company_id": ab["id"], "name": "Musikskolan"})
    line = {"description": "Lektion", "quantity": 1, "unit_price": 1000, "vat_rate": 25}
    sold = books.post(
        "/api/invoices/",
        {
            "company_id": ab["id"],
            "customer_id": customer["id"],
            "invoice_date": day(-1),
            "due_date": (TODAY - timedelta(days=1)).isoformat(),
            "invoice_lines": [line],
        },
    )
    books.post(f"/api/invoices/{sold['id']}/send")
    paid = {"paid_date": day(), "paid_amount": 250}
    books.post(f"/api/invoices/{sold['id']}/mark-paid", paid)

    books.post(
        "/api/expenses/",
        {
            "company_id": ab["id"],
            "employee_name": "Kim",
            "expense_date": day(),
            "description": "Tågbiljett",
            "amount": 212,
            "vat_amount": 12,
            "expense_account_id": ab["accounts"][YEAR][5800],
        },
    )
    return {
        "books": books,
        "ab": ab,
        "firm": firm,
        "unused": unused,
        "receipt": receipt,
        "sold": sold,
        "ab_key": books.key(ab),
        "firm_key": books.key(firm),
        "both_key": books.key(ab, firm),
    }


# --- asking ----------------------------------------------------------------------------------------------------------


def ask(key, question, mode="auto"):
    async def run():
        async with create_mcp_http_client(headers={"Authorization": f"Bearer {key}"}) as http:
            async with Client(streamable_http_client(MCP, http_client=http), mode=mode) as client:
                return await question(client)

    return asyncio.run(run())


def result(key, tool, **arguments):
    return ask(key, lambda client: client.call_tool(tool, arguments))


@pytest.fixture
def ab(world):
    def call(tool, **arguments):
        found = result(world["ab_key"], tool, **arguments)
        assert not found.is_error, found.content[0].text
        return json.loads(found.content[0].text)

    return call


@pytest.fixture
def refused(world):
    def call(tool, key="ab_key", **arguments):
        found = result(world[key], tool, **arguments)
        assert found.is_error, found.content[0].text
        return found.content[0].text

    return call


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_connects_the_old_and_the_new_way(world, mode):
    async def look(client):
        return client.instructions, (await client.list_tools()).tools

    instructions, tools = ask(world["ab_key"], look, mode)
    assert "get_company_context" in instructions and len(tools) == 14


def test_as_a_program_on_the_same_computer(world):
    def start(key):
        env = {**os.environ, "REKNIR_API_URL": REKNIR, "REKNIR_API_KEY": key}
        return StdioServerParameters(command=sys.executable, args=["-m", "reknir_mcp"], env=env)

    async def run():
        async with Client(stdio_client(start(world["firm_key"]))) as client:
            return await client.call_tool("get_company_context", {})

    assert json.loads(asyncio.run(run()).content[0].text)["company"]["name"] == "Annas Musik"

    without = start("")
    stopped = subprocess.run([without.command, *without.args], env=without.env, capture_output=True, timeout=30)
    assert stopped.returncode == 1 and b"REKNIR_API_KEY saknas" in stopped.stderr


def test_every_tool_is_covered(world):
    tools = ask(world["ab_key"], lambda client: client.list_tools()).tools
    with open(__file__, encoding="utf-8") as f:
        source = f.read()
    # get_guide never asks Reknir and is tested in test_server.py
    assert [t.name for t in tools if f'"{t.name}"' not in source and t.name != "get_guide"] == []


# --- the company -----------------------------------------------------------------------------------------------------


def test_each_company_gets_its_own_rules(world, ab):
    limited = ab("get_company_context")
    assert limited["company_form"]["form"] == "limited_company" and limited["vat"]["registered"] is True
    assert "2893" in " ".join(limited["rules"]) and "Faktureringsmetoden" in " ".join(limited["rules"])
    assert limited["customer_invoices"]["overdue_count"] == 1

    firm = result(world["firm_key"], "get_company_context").content[0].text
    rules = " ".join(json.loads(firm)["rules"])
    assert "2018" in rules and "får inte dras av" in rules and "Kontantmetoden" in rules
    assert "850312" not in firm  # the owner's personnummer


def test_a_key_only_reaches_its_own_companies(world, refused):
    listing = f"{world['ab']['id']} = Notställ & Ljud AB, {world['firm']['id']} = Annas Musik"
    assert listing in refused("get_company_context", key="both_key")
    found = result(world["both_key"], "get_company_context", company_id=world["firm"]["id"])
    assert json.loads(found.content[0].text)["company"]["name"] == "Annas Musik"
    assert "inget företag med id" in refused("search_accounts", company_id=world["firm"]["id"])
    text = refused("get_document", key="firm_key", document_id=world["receipt"]["id"])
    assert "inte rätt" in text


def test_a_withdrawn_key_stops_at_once(world):
    books = world["books"]
    key = books.key(world["ab"])
    assert not result(key, "get_company_context").is_error
    account = books.http.get("/api/auth/service-accounts").json()[-1]
    assert books.http.delete(f"/api/auth/service-accounts/{account['id']}").status_code == 204
    response = httpx2.post(MCP, json={}, headers={"Authorization": f"Bearer {key}"})
    assert response.status_code == 401


# --- accounts and verifications --------------------------------------------------------------------------------------


def test_accounts(ab):
    by_number = ab("search_accounts", query="54")["accounts"]
    assert {5410, 5460} == {a["account_number"] for a in by_number}
    by_name = ab("search_accounts", query="ingående moms")["accounts"]
    assert 2640 in {a["account_number"] for a in by_name}
    used = ab("search_accounts", in_use=True)["accounts"]
    assert {"account_number": 5410, "name": "Förbrukningsinventarier", "balance": 1200.0} in used
    assert all(a["balance"] for a in used)
    assert "BAS" in ab("search_accounts", query="finns inte")["hint"]


def test_account_ledger(ab, refused):
    ledger = ab("get_account_ledger", account_number=1930)
    assert ledger["account"].startswith("1930 ") and ledger["transactions"] == len(ledger["entries"])
    assert ledger["closing_balance"] == ledger["entries"][-1]["balance"]
    first = ab("get_account_ledger", account_number=1930, limit=1)
    assert first["next_offset"] == 1 and first["entries"] == ledger["entries"][:1]
    second = ab("get_account_ledger", account_number=1930, limit=1, offset=1)
    assert second["entries"] == ledger["entries"][1:2]
    earlier = ab("get_account_ledger", account_number=1930, from_date=f"{LAST_YEAR}-11-01")
    assert earlier["fiscal_year"] == str(LAST_YEAR) and earlier["entries"][0]["debit"] == 12500
    assert "finns inte" in refused("get_account_ledger", account_number=1234)


def test_verifications(ab, refused):
    found = ab("search_verifications", query="notställ")["verifications"]
    assert [v["amount"] for v in found] == [1000.0, 500.0]  # the latest first
    latest = ab("get_verification", number=found[0]["number"].lower())
    assert [(row["account"][:4], row.get("debit"), row.get("credit")) for row in latest["lines"]] == [
        ("5410", 800.0, None),
        ("2640", 200.0, None),
        ("1930", None, 1000.0),
    ]
    assert latest["documents"][0]["file"] == "kvitto-musikbutiken.pdf"

    without = ab("search_verifications", query="notställ", without_document=True)
    assert without["total"] == 1 and without["verifications"][0]["amount"] == 500.0
    assert ab("search_verifications", account_number=6110)["verifications"]
    assert len(ab("search_verifications", fiscal_year=str(LAST_YEAR))["verifications"]) == 1
    page = ab("search_verifications", limit=1)
    assert page["next_offset"] == 1 and len(page["verifications"]) == 1

    wrong = ab("search_verifications", query="Musikbutiken, fel konto")["verifications"]
    linked = [ab("get_verification", number=v["number"]) for v in wrong]
    assert {v.get("reversed_by") or v.get("reverses") for v in linked} == {v["number"] for v in wrong}

    assert "Numren börjar om" in refused("get_verification", number="A999")
    assert "A12" in refused("get_verification", number="tolv")
    assert str(LAST_YEAR) in refused("get_verification", number="A1", fiscal_year="1999")


def test_similar_bookings_show_the_usual_accounts(ab):
    found = ab("find_similar_bookings", text="Musikbutiken")
    assert len(found["bookings"]) == 2  # not the one that was reversed
    assert {(a["account"][:4], a["side"], a["times"]) for a in found["accounts_used"]} == {
        ("5410", "debet", 2),
        ("2640", "debet", 2),
        ("1930", "kredit", 2),
    }
    assert ab("find_similar_bookings", text="Musikbutiken Stockholm")["searched_for"] == "Musikbutiken"
    assert "Inget liknande" in ab("find_similar_bookings", text="Okänd säljare")["hint"]


# --- invoices, contacts, expenses ------------------------------------------------------------------------------------


def test_invoices(world, ab):
    found = ab("search_invoices", kind="supplier", query="10482")
    assert found["invoices"][0]["supplier"] == "Strängar AB" and found["left_to_pay"] == 250.0
    invoice = ab("get_invoice", kind="supplier", invoice_id=found["invoices"][0]["invoice_id"])
    assert invoice["lines"][0]["account"] == "5460 Förbrukningsmaterial" and invoice["vat"] == 50.0
    booked = ab("get_verification", number=invoice["verification"])
    assert "2440" in " ".join(row["account"] for row in booked["lines"])

    overdue = ab("search_invoices", kind="customer", status="overdue")["invoices"]
    assert overdue[0]["left_to_pay"] == 1000.0 and overdue[0]["overdue"] is True
    sold = ab("get_invoice", kind="customer", invoice_id=world["sold"]["id"])
    assert sold["customer"] == "Musikskolan" and sold["payments"][0]["amount"] == 250.0
    assert sold["verification"] and sold["payments"][0]["verification"]
    for status in ("draft", "paid", "cancelled"):
        assert ab("search_invoices", kind="customer", status=status)["total"] == 0
    assert ab("search_invoices", kind="supplier", status="unpaid")["total"] == 1


def test_contacts(ab):
    assert ab("search_contacts", kind="customer")["contacts"][0]["name"] == "Musikskolan"
    for query in ("strängar", "555-1234", "5551234"):
        assert ab("search_contacts", kind="supplier", query=query)["contacts"][0]["bankgiro"] == "555-1234"
    assert ab("search_contacts", kind="supplier", query="Okänd")["total"] == 0


def test_expenses(ab):
    expense = ab("list_expenses", status="draft")["expenses"][0]
    assert (expense["person"], expense["amount"], expense["vat"]) == ("Kim", 212.0, 12.0)
    assert expense["account"].startswith("5800 ")
    assert ab("list_expenses", status="paid")["total"] == 0


# --- reports ---------------------------------------------------------------------------------------------------------


def test_reports_agree_with_each_other(ab):
    income = ab("get_report", report="income_statement")
    assert income["revenue"]["total"] == 1000.0 and income["revenue"]["accounts"][0]["amount"] == 1000.0
    assert income["result"] == income["revenue"]["total"] - income["expenses"]["total"]
    balance = ab("get_report", report="balance_sheet")
    assert balance["balanced"] is True and balance["result_not_yet_in_equity"] == income["result"]
    trial = ab("get_report", report="trial_balance")
    assert trial["balanced"] is True and abs(sum(a["closing"] for a in trial["accounts"])) < 0.01
    assert ab("get_report", report="monthly_result")["total"]["profit"] == income["result"]


def test_aging(ab):
    assert ab("get_report", report="customer_aging")["total"] == 1000.0
    supplier = ab("get_report", report="supplier_aging")
    assert supplier["by_contact"] == [{"name": "Strängar AB", "total": 250.0}]


def test_vat_report(ab, refused):
    last_year = ab("get_report", report="vat", fiscal_year=str(LAST_YEAR))
    boxes = {b["box"]: b["amount"] for b in last_year["boxes"]}
    assert boxes["05"] == 10000 and boxes["10"] == 2500 and last_year["to_pay"] == 2500
    latest = ab("get_report", report="vat")
    assert latest["to_date"] < TODAY.isoformat()
    assert (date.fromisoformat(latest["to_date"]) - date.fromisoformat(latest["from_date"])).days in range(88, 93)
    assert "inte momsregistrerat" in refused("get_report", key="firm_key", report="vat")
    assert "Ange både" in refused("get_report", report="vat", from_date=f"{YEAR}-01-01")
    assert "helt räkenskapsår" in refused("get_report", report="income_statement", from_date=f"{YEAR}-01-01")


# --- documents -------------------------------------------------------------------------------------------------------


def test_documents(world, ab, refused):
    listed = ab("list_documents")["documents"]
    receipt = next(d for d in listed if d["document_id"] == world["receipt"]["id"])
    booked = ab("get_verification", number=receipt["belongs_to"][0]["verification"])
    assert booked["documents"][0]["document_id"] == receipt["document_id"]
    unused = ab("list_documents", unused=True)["documents"]
    assert [d["document_id"] for d in unused] == [world["unused"]["id"]]

    text, image = result(world["ab_key"], "get_document", document_id=receipt["document_id"]).content
    assert json.loads(text.text)["text"] == "Musikbutiken 1000 kr" and image.mime_type == "image/jpeg"
    _, photo = result(world["ab_key"], "get_document", document_id=world["unused"]["id"]).content
    assert len(photo.data) < 200_000
    assert "Sidan 2 finns inte" in refused("get_document", document_id=receipt["document_id"], page_number=2)
    assert "Finns inte" in refused("get_document", document_id=99999)
