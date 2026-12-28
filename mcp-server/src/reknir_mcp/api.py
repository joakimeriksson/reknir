"""Calls to Reknir's REST API with the caller's own API key.

Every rule about who may see what lives in Reknir. This server holds no key and no
data of its own: it passes on the key that came with the request.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any
from urllib.parse import urlsplit

import httpx2
from mcp.server.mcpserver.exceptions import ToolError

KEY_PREFIX = "rknr_"
# A key, or what a program gets when it signs in
CREDENTIALS = (KEY_PREFIX, "rkna_")
# Rows read from Reknir when the filtering is done here
MAX_ROWS = 1000
VERIFICATION_NUMBER = re.compile(r"^\s*([A-Za-zÅÄÖåäö]+)\s*-?\s*(\d+)\s*$")


class Unreachable(ToolError):
    """Reknir did not answer."""


def _reason(response: httpx2.Response) -> str:
    """What Reknir said was wrong. A validation error becomes "field: message"."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return ""
    if isinstance(detail, list):
        return "; ".join(f"{'.'.join(str(p) for p in e.get('loc', [])[1:])}: {e.get('msg')}" for e in detail)
    return str(detail or "")


class Reknir:
    """The connection to one Reknir installation, shared by all requests."""

    def __init__(self, base_url: str, web_url: str | None = None, transport: httpx2.AsyncBaseTransport | None = None):
        """``web_url`` is the address people open Reknir at. Links to proposals and uploads need it."""
        self.base_url = base_url.rstrip("/")
        self.web_url = (web_url or "").rstrip("/") or None
        self._http = httpx2.AsyncClient(base_url=self.base_url, timeout=30, transport=transport)

    async def request(
        self, key: str, path: str, params: dict[str, Any] | None = None, body: dict | None = None
    ) -> httpx2.Response:
        """GET, or POST when there is a body."""
        params = {k: v.isoformat() if isinstance(v, date) else v for k, v in (params or {}).items() if v is not None}
        method = "GET" if body is None else "POST"
        headers = {"Authorization": f"Bearer {key}"}
        try:
            return await self._http.request(method, path, params=params, json=body, headers=headers)
        except httpx2.HTTPError as exc:
            raise Unreachable("Reknir svarar inte just nu. Försök igen om en stund.") from exc

    async def accepts(self, key: str) -> bool:
        response = await self.request(key, "/api/auth/me")
        if response.status_code >= 500:
            raise Unreachable("Reknir svarar inte just nu. Försök igen om en stund.")
        return response.status_code == 200

    async def sign_in_page(self) -> str | None:
        """Where a program finds out how to sign in, or None when this Reknir only takes keys."""
        well_known = "/.well-known/oauth-protected-resource"
        try:
            response = await self._http.get(well_known)
        except httpx2.HTTPError as exc:
            raise Unreachable("Reknir svarar inte just nu. Försök igen om en stund.") from exc
        if response.status_code != 200:
            return None
        url = urlsplit(response.json()["resource"])
        return f"{url.scheme}://{url.netloc}{well_known}{url.path}"


class Session:
    """What one tool call needs: the key it came with, and the company and year it is about."""

    def __init__(self, reknir: Reknir, key: str):
        self._reknir = reknir
        self._key = key

    async def response(self, path: str, body: dict | None = None, **params: Any) -> httpx2.Response:
        response = await self._reknir.request(self._key, path, params, body)
        if response.status_code < 400:
            return response
        reason = _reason(response)
        if response.status_code == 401:
            raise ToolError(
                "Reknir godtar inte anslutningen längre. Anslut på nytt, eller skapa en ny nyckel under Användare."
            )
        if response.status_code == 403:
            raise ToolError(f"Anslutningen har inte rätt till detta. {reason}".strip())
        if response.status_code == 404:
            raise ToolError(f"Finns inte i Reknir. {reason}".strip())
        if response.status_code < 500:
            raise ToolError(f"Det gick inte. {reason}".strip())
        raise ToolError("Något gick fel i Reknir. Försök igen. Kommer felet tillbaka: be användaren titta i Reknir.")

    async def get(self, path: str, **params: Any) -> Any:
        return (await self.response(path, **params)).json()

    async def get_all(self, paths: list[str]) -> list[Any]:
        return list(await asyncio.gather(*(self.get(path) for path in paths)))

    async def company(self, company_id: int | None) -> dict:
        """The company asked for, or the only one the key has."""
        companies = await self.get("/api/companies/")
        if not companies:
            raise ToolError("Anslutningen har inget företag. Välj företag för bot-kontot under Användare i Reknir.")
        if company_id is None and len(companies) == 1:
            return companies[0]
        for company in companies:
            if company["id"] == company_id:
                return company
        listing = ", ".join(f"{c['id']} = {c['name']}" for c in companies)
        if company_id is None:
            raise ToolError(f"Anslutningen gäller flera företag. Ange company_id: {listing}.")
        raise ToolError(f"Anslutningen har inget företag med id {company_id}. Välj bland: {listing}.")

    async def fiscal_year(self, company: dict, label: str | None = None, at: date | None = None) -> dict:
        """The year with this label, or the one with the date ``at`` (today when not given)."""
        years = await self.get("/api/fiscal-years/", company_id=company["id"])
        if not years:
            raise ToolError("Företaget har inget räkenskapsår. Det måste läggas upp i Reknir först.")
        years.sort(key=lambda y: y["start_date"])
        labels = ", ".join(y["label"] for y in years)
        if label is not None:
            for year in years:
                if year["label"] == label.strip():
                    return year
            raise ToolError(f"Det finns inget räkenskapsår som heter {label}. Välj bland: {labels}.")
        day = (at or date.today()).isoformat()
        for year in years:
            if year["start_date"] <= day <= year["end_date"]:
                return year
        if at is not None:
            raise ToolError(f"Inget räkenskapsår omfattar {day}. Välj bland: {labels}.")
        return years[-1]

    async def accounts(self, company: dict, year: dict) -> list[dict]:
        return await self.get(
            "/api/accounts/", company_id=company["id"], fiscal_year_id=year["id"], active_only="false"
        )

    async def verification(self, company: dict, year: dict, number: str) -> tuple[str, int]:
        """The number as Reknir writes it, such as A12, and the id."""
        parsed = VERIFICATION_NUMBER.match(number)
        if parsed is None:
            raise ToolError("Skriv numret med serie, till exempel A12.")
        wanted = parsed[1].upper() + str(int(parsed[2]))
        found = await self.get(
            "/api/verifications/", company_id=company["id"], fiscal_year_id=year["id"], search=wanted, limit=MAX_ROWS
        )
        for v in found:
            if f"{v['series'].upper()}{v['verification_number']}" == wanted:
                return wanted, v["id"]
        raise ToolError(
            f"{wanted} finns inte i {year['label']}. Numren börjar om varje år, så pröva ett annat fiscal_year."
        )

    async def verification_numbers(self, ids: set[int | None]) -> dict[int, str]:
        """Verification ids to numbers such as A12."""
        found = await self.get_all([f"/api/verifications/{i}" for i in sorted(i for i in ids if i)])
        return {v["id"]: f"{v['series']}{v['verification_number']}" for v in found}
