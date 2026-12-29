"""The login that AI programs use when they do not take a key: see oauth_service."""

import base64
import binascii
import time
from urllib.parse import unquote_plus

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_active_user
from app.models.user import User
from app.schemas.oauth import (
    AuthorizeDecision,
    AuthorizeRequest,
    AuthorizeResult,
    ClientRegistration,
    Connection,
    ConnectionRequest,
    SignInSettings,
    SignInSwitch,
)
from app.services import oauth_service
from app.services.oauth_service import LOOPBACK, SCOPE, OAuthError

router = APIRouter(tags=["oauth"])

NO_STORE = {"Cache-Control": "no-store"}


def _issuer(db: Session = Depends(get_db)) -> str:
    if not oauth_service.is_on(db):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Inloggningen för AI-program är avstängd. En administratör slår på den under Användare.",
        )
    base = oauth_service.issuer()
    if base is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI-program kan bara logga in när APP_URL är en adress med https.",
        )
    return base


def _oauth_error(exc: OAuthError) -> JSONResponse:
    headers = {**NO_STORE, **({"WWW-Authenticate": "Basic"} if exc.status_code == 401 else {})}
    return JSONResponse({"error": exc.error, "error_description": exc.description}, exc.status_code, headers)


# --- where everything is ---------------------------------------------------------------------------------------------


@router.get("/.well-known/oauth-protected-resource/mcp")
@router.get("/.well-known/oauth-protected-resource", include_in_schema=False)
def protected_resource(base: str = Depends(_issuer)):
    """PUBLIC: Where to sign in to use the MCP server (RFC 9728). The MCP server points here."""
    return {
        "resource": oauth_service.resource(base),
        "resource_name": "Reknir",
        "authorization_servers": [base],
        "bearer_methods_supported": ["header"],
    }


@router.get("/.well-known/oauth-authorization-server")
def authorization_server(base: str = Depends(_issuer)):
    """PUBLIC: How to sign in (RFC 8414)."""
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",  # a page in the frontend
        "token_endpoint": f"{base}/api/oauth/token",
        "registration_endpoint": f"{base}/api/oauth/register",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_basic", "client_secret_post"],
        "scopes_supported": [SCOPE],
        "authorization_response_iss_parameter_supported": True,
    }


# --- for the program -------------------------------------------------------------------------------------------------


@router.post("/api/oauth/register", dependencies=[Depends(_issuer)])
async def register_client(request: Request, db: Session = Depends(get_db)):
    """PUBLIC: A program introduces itself (RFC 7591). That gives no access to anything."""
    try:
        data = ClientRegistration.model_validate_json(await request.body())
        client, method, secret = oauth_service.register(db, data)
    except ValidationError:
        return _oauth_error(OAuthError("invalid_client_metadata", "redirect_uris is required, as a list"))
    except OAuthError as exc:
        return _oauth_error(exc)
    answer = {
        "client_id": client.id,
        "client_id_issued_at": int(time.time()),
        "client_name": client.name,
        "redirect_uris": data.redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": method,
        "scope": SCOPE,
    }
    if secret:
        answer |= {"client_secret": secret, "client_secret_expires_at": 0}
    return JSONResponse(answer, status.HTTP_201_CREATED, NO_STORE)


def _basic(header: str) -> tuple[str | None, str | None]:
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic":
        return None, None
    try:
        name, _, secret = base64.b64decode(value, validate=True).decode().partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return None, None
    return unquote_plus(name), unquote_plus(secret)


@router.post("/api/oauth/token")
async def token(request: Request, base: str = Depends(_issuer), db: Session = Depends(get_db)):
    """PUBLIC: Exchange a one-time code or a refresh token for a new access token (RFC 6749)."""
    form = {name: value for name, value in (await request.form()).items() if isinstance(value, str)}
    client_id, secret = _basic(request.headers.get("authorization", ""))
    try:
        client = oauth_service.authenticate_client(
            db, client_id or form.get("client_id"), secret or form.get("client_secret")
        )
        grant_type = form.get("grant_type")
        if grant_type == "authorization_code":
            tokens = oauth_service.exchange_code(
                db,
                client,
                form.get("code", ""),
                form.get("code_verifier", ""),
                form.get("redirect_uri"),
                form.get("resource"),
                base,
            )
        elif grant_type == "refresh_token":
            tokens = oauth_service.refresh(db, client, form.get("refresh_token", ""))
        else:
            raise OAuthError("unsupported_grant_type", "Use authorization_code or refresh_token")
    except OAuthError as exc:
        return _oauth_error(exc)
    return JSONResponse(tokens, headers=NO_STORE)


# --- for the person --------------------------------------------------------------------------------------------------


def _may_connect(person: User = Depends(get_current_active_user)) -> User:
    """The same people who may create a key"""
    if person.is_service_account or not person.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bara en administratör kan ansluta ett AI-program till Reknir.",
        )
    return person


@router.get("/api/oauth/settings", response_model=SignInSettings)
def get_sign_in_settings(person: User = Depends(_may_connect), db: Session = Depends(get_db)):
    """Admin: Whether AI programs may sign in."""
    return SignInSettings(enabled=oauth_service.is_on(db), possible=oauth_service.issuer() is not None)


@router.put("/api/oauth/settings", response_model=SignInSettings)
def update_sign_in_settings(switch: SignInSwitch, person: User = Depends(_may_connect), db: Session = Depends(get_db)):
    """Admin: Turn it on or off. Off also stops the programs that have signed in. Keys are not affected."""
    oauth_service.turn(db, switch.enabled, person)
    return get_sign_in_settings(person, db)


@router.get("/api/oauth/authorize", response_model=ConnectionRequest)
def get_connection_request(
    request: AuthorizeRequest = Depends(),
    person: User = Depends(_may_connect),
    base: str = Depends(_issuer),
    db: Session = Depends(get_db),
):
    """Admin: Who wants to connect, for the page where that is decided."""
    client, redirect_uri = oauth_service.check_request(db, request, base)
    host = oauth_service.host_of(redirect_uri)
    account = oauth_service.connected_account(db, person.id, client, host)
    return ConnectionRequest(
        client_name=client.name,
        host=host,
        is_this_computer=host in LOOPBACK,
        current=Connection(access_level=account.access_level, company_ids=account.company_ids) if account else None,
    )


@router.post("/api/oauth/authorize", response_model=AuthorizeResult)
def decide_connection(
    decision: AuthorizeDecision,
    person: User = Depends(_may_connect),
    base: str = Depends(_issuer),
    db: Session = Depends(get_db),
):
    """Admin: Allow or refuse. The answer is the address to send the browser back to."""
    if not decision.allow:
        return AuthorizeResult(redirect_to=oauth_service.refuse(db, decision, base))
    return AuthorizeResult(redirect_to=oauth_service.allow(db, person, decision, base))
