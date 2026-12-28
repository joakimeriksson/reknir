"""The server over HTTP: every request needs a working API key and has to come to a known address."""

from __future__ import annotations

from urllib.parse import urlsplit

from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from reknir_mcp.api import KEY_PREFIX, Reknir, Unreachable
from reknir_mcp.server import create_server

PATH = "/mcp"
LOCAL = ["localhost", "127.0.0.1", "[::1]"]
# Websites whose AI may connect from the browser. Most connect from their own servers and send no origin at all.
AI_SITES = [
    "https://claude.ai",
    "https://claude.com",
    "https://chatgpt.com",
    "https://gemini.google.com",
    "https://chat.mistral.ai",
]


def bearer_key(headers: Headers) -> str | None:
    scheme, _, key = headers.get("authorization", "").partition(" ")
    key = key.strip()
    return key if scheme.lower() == "bearer" and key.startswith(KEY_PREFIX) else None


class RequireKey:
    """401 without a key Reknir accepts, so a wrong key shows when connecting and not in the middle of the work."""

    def __init__(self, app: ASGIApp, reknir: Reknir):
        self.app = app
        self.reknir = reknir

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].rstrip("/") == PATH:
            refusal = await self._refusal(bearer_key(Headers(scope=scope)))
            if refusal is not None:
                await refusal(scope, receive, send)
                return
        await self.app(scope, receive, send)

    async def _refusal(self, key: str | None) -> JSONResponse | None:
        try:
            if key is not None and await self.reknir.accepts(key):
                return None
        except Unreachable as exc:
            return JSONResponse({"error": str(exc)}, status_code=503)
        return JSONResponse(
            {"error": f"En API-nyckel från Reknir krävs: Authorization: Bearer {KEY_PREFIX}..."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )


def _listed(text: str | None) -> list[str]:
    return [part.strip().rstrip("/") for part in (text or "").split(",") if part.strip()]


def security(
    app_url: str | None, extra_hosts: str | None = None, extra_origins: str | None = None
) -> TransportSecuritySettings:
    """Only requests to Reknir's own address or to this computer, so another website cannot reach the server
    through somebody's browser."""
    hosts = _listed(extra_hosts)
    origins = [*AI_SITES, *_listed(extra_origins)]
    url = urlsplit(app_url or "")
    if url.hostname:
        hosts.append(url.hostname)
        origins.append(f"{url.scheme}://{url.netloc}")
    hosts += LOCAL
    return TransportSecuritySettings(
        allowed_hosts=[*hosts, *(f"{h}:*" for h in hosts)],
        allowed_origins=[*origins, *(f"http://{h}:*" for h in LOCAL)],
    )


def http_app(
    reknir: Reknir, app_url: str | None = None, extra_hosts: str | None = None, extra_origins: str | None = None
) -> ASGIApp:
    server = create_server(reknir)

    @server.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    app = server.streamable_http_app(
        streamable_http_path=PATH,
        json_response=True,
        stateless_http=True,
        transport_security=security(app_url, extra_hosts, extra_origins),
    )
    return RequireKey(app, reknir)
