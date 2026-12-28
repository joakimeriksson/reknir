"""The server over HTTP: every request needs a login or a key that works, and has to come to a known address."""

from __future__ import annotations

from urllib.parse import urlsplit

from mcp.server.transport_security import TransportSecuritySettings
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from reknir_mcp.api import CREDENTIALS, KEY_PREFIX, Reknir, Unreachable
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
    """The key, or the token of a program that has signed in. Reknir knows what each may do."""
    scheme, _, key = headers.get("authorization", "").partition(" ")
    key = key.strip()
    return key if scheme.lower() == "bearer" and key.startswith(CREDENTIALS) else None


class RequireKey:
    """401 without a login or a key that Reknir accepts, so what is wrong shows when connecting.

    The answer says where to sign in. That is how programs without a field for a key,
    such as ChatGPT, know that they can.
    """

    def __init__(self, app: ASGIApp, reknir: Reknir):
        self.app = app
        self.reknir = reknir

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].rstrip("/") == PATH:
            refusal = await self._refusal(Headers(scope=scope))
            if refusal is not None:
                await refusal(scope, receive, send)
                return
        await self.app(scope, receive, send)

    async def _refusal(self, headers: Headers) -> JSONResponse | None:
        key = bearer_key(headers)
        try:
            if key is not None and await self.reknir.accepts(key):
                return None
            page = await self.reknir.sign_in_page()
        except Unreachable as exc:
            return JSONResponse({"error": str(exc)}, status_code=503)
        details = ['error="invalid_token"'] if "authorization" in headers else []
        if page:
            details.append(f'resource_metadata="{page}"')
        return JSONResponse(
            {"error": f"Logga in, eller skicka en nyckel från Reknir: Authorization: Bearer {KEY_PREFIX}..."},
            status_code=401,
            headers={"WWW-Authenticate": " ".join(["Bearer", ", ".join(details)]).strip()},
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
