"""Calls to Reknir's REST API with the caller's own API key.

Every rule about who may see what lives in Reknir. This server holds no key and no
data of its own: it passes on the key that came with the request.
"""

from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any

import httpx2
from mcp.server.mcpserver.exceptions import ToolError

KEY_PREFIX = "rknr_"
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

    def __init__(self, base_url: str, transport: httpx2.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self._http = httpx2.AsyncClient(base_url=self.base_url, timeout=30, transport=transport)

    async def request(self, key: str, path: str, params: dict[str, Any] | None = None) -> httpx2.Response:
        params = {k: v.isoformat() if isinstance(v, date) else v for k, v in (params or {}).items() if v is not None}
        try:
            return await self._http.get(path, params=params, headers={"Authorization": f"Bearer {key}"})
        except httpx2.HTTPError as exc:
            raise Unreachable("Reknir svarar inte just nu. Försök igen om en stund.") from exc

    async def accepts(self, key: str) -> bool:
        response = await self.request(key, "/api/auth/me")
        if response.status_code >= 500:
            raise Unreachable("Reknir svarar inte just nu. Försök igen om en stund.")
        return response.status_code == 200


class Session:
    """What one tool call needs: the key it came with, and the company and year it is about."""

    def __init__(self, reknir: Reknir, key: str):
        self._reknir = reknir
        self._key = key

    async def response(self, path: str, **params: Any) -> httpx2.Response:
        response = await self._reknir.request(self._key, path, params)
        if response.status_code < 400:
            return response
        reason = _reason(response)
        if response.status_code == 401:
            raise ToolError("Reknir godtar inte nyckeln. Den kan vara spärrad. Skapa en ny under Användare i Reknir.")
        if response.status_code == 403:
            raise ToolError(f"Nyckeln har inte rätt till detta. {reason}".strip())
        if response.status_code == 404:
            raise ToolError(f"Finns inte i Reknir. {reason}".strip())
        if response.status_code < 500:
            raise ToolError(f"Reknir godtog inte frågan. {reason}".strip())
        raise ToolError("Något gick fel i Reknir. Försök igen. Kommer felet tillbaka: be användaren titta i Reknir.")

    async def get(self, path: str, **params: Any) -> Any:
        return (await self.response(path, **params)).json()

    async def get_all(self, paths: list[str]) -> list[Any]:
        return list(await asyncio.gather(*(self.get(path) for path in paths)))

    async def company(self, company_id: int | None) -> dict:
        """The company asked for, or the only one the key has."""
        companies = await self.get("/api/companies/")
        if not companies:
            raise ToolError("Nyckeln har inget företag. Välj företag för bot-kontot under Användare i Reknir.")
        if company_id is None and len(companies) == 1:
            return companies[0]
        for company in companies:
            if company["id"] == company_id:
                return company
        listing = ", ".join(f"{c['id']} = {c['name']}" for c in companies)
        if company_id is None:
            raise ToolError(f"Nyckeln gäller flera företag. Ange company_id: {listing}.")
        raise ToolError(f"Nyckeln har inget företag med id {company_id}. Välj bland: {listing}.")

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

    async def verification_numbers(self, ids: set[int | None]) -> dict[int, str]:
        """Verification ids to numbers such as A12."""
        found = await self.get_all([f"/api/verifications/{i}" for i in sorted(i for i in ids if i)])
        return {v["id"]: f"{v['series']}{v['verification_number']}" for v in found}
