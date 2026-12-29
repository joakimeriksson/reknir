"""The chat's tools against the real API: what they send has to be what the API accepts."""

import asyncio
from datetime import date

import httpx
import pytest

from app.models.company import Company
from app.models.invoice import InvoiceStatus
from app.services import ai_api_client, ai_tools
from app.services.ai_api_client import AIAPIClient
from app.services.ledger_service import PostingLine, post_verification


@pytest.fixture
def run(client, auth_headers, monkeypatch):
    """Run a tool with the calls going to the test client. Returns the result and the requests."""
    seen = []

    class Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, params=None, headers=None):
            seen.append((url, params))
            response = client.get(url, params=params, headers=headers)
            return httpx.Response(response.status_code, content=response.content, request=httpx.Request("GET", url))

    monkeypatch.setattr(ai_api_client.httpx, "AsyncClient", Client)
    api = AIAPIClient("http://testserver", auth_headers["Authorization"].removeprefix("Bearer "))

    def run(tool, args, company, fiscal_year):
        seen.clear()
        return asyncio.run(ai_tools.execute_tool(api, tool, args, company.id, fiscal_year and fiscal_year.id)), seen

    return run


@pytest.fixture
def two_years(db_session, factory, test_user):
    """25 kr of output VAT in 2024 and 100 kr in 2025, of which 40 kr in May."""
    company: Company = factory.create_company(user=test_user)
    years = [factory.create_fiscal_year(company, year=y) for y in (2024, 2025)]
    for year, when, vat in [
        (years[0], date(2024, 5, 2), 25),
        (years[1], date(2025, 5, 2), 40),
        (years[1], date(2025, 9, 2), 60),
    ]:
        post_verification(
            db_session,
            company_id=company.id,
            fiscal_year=year,
            series="A",
            transaction_date=when,
            description=f"Försäljning {when}",
            lines=[PostingLine(1930, debit=vat * 5), PostingLine(3001, credit=vat * 4), PostingLine(2611, credit=vat)],
        )
    db_session.commit()
    return company, years


def test_vat_report_is_for_the_chosen_year_or_period(run, two_years):
    company, (y2024, y2025) = two_years

    def outgoing(args, year):
        result, _ = run("get_vat_report", args, company, year)
        assert result["success"], result
        return result["data"]["outgoing_vat"]["total"]

    assert outgoing({}, y2024) == 25
    assert outgoing({}, y2025) == 100
    assert outgoing({"start_date": "2025-04-01", "end_date": "2025-06-30"}, y2025) == 40

    result, _ = run("get_vat_report", {}, company, None)  # never the sum of all years
    assert not result["success"] and "start_date" in result["error"]


def test_supplier_invoice_statuses_are_those_of_the_api(run, two_years):
    company, (_, year) = two_years
    tool = next(t["function"] for t in ai_tools.TOOL_DEFINITIONS if t["function"]["name"] == "list_supplier_invoices")
    statuses = tool["parameters"]["properties"]["status"]["enum"]
    assert set(statuses) == {s.value for s in InvoiceStatus}
    for status in statuses:
        result, _ = run("list_supplier_invoices", {"status": status}, company, year)
        assert result["success"], result


def test_company_info_has_the_rules_for_the_company(run, two_years):
    company, (_, year) = two_years
    result, _ = run("get_company_info", {}, company, year)
    assert result["success"], result
    assert result["data"]["vat"]["registered"] is True and result["data"]["rules"]


def test_verifications_can_be_searched(run, two_years):
    company, (_, year) = two_years
    result, _ = run("list_verifications", {"search": "2025-09", "account_number": 2611}, company, year)
    assert [v["description"] for v in result["data"]] == ["Försäljning 2025-09-02"]
