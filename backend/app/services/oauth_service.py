"""Lets an AI program sign in to Reknir instead of using a key (OAuth 2.1, as MCP describes it).

1. The program introduces itself (``register``).
2. It sends the person to Reknir, who logs in as usual and chooses companies and level (``check_request``, ``allow``).
3. The program exchanges a one-time code for tokens (``exchange_code``, ``refresh``).

An administrator has to turn this on first (``turn``). What comes out is an ordinary service account, so the level, the list under Användare and
the way to stop it are the same as for a key. The token is made for one place, Reknir's MCP
server, which is a way in to the same REST API as a key opens.
"""

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.ai_assistant import AISettings
from app.models.company import Company
from app.models.oauth import OAuthClient, OAuthGrant, OAuthToken
from app.models.user import CompanyUser, User
from app.schemas.oauth import AuthorizeDecision, AuthorizeRequest, ClientRegistration
from app.services import audit_service
from app.services.auth_service import new_service_account

ACCESS_TOKEN_PREFIX = "rkna_"
REFRESH_TOKEN_PREFIX = "rknf_"
CODE_LIFETIME = timedelta(minutes=5)
ACCESS_LIFETIME = timedelta(hours=1)
REFRESH_LIFETIME = timedelta(days=90)  # counted from the last use
# A program that asks twice at once, or misses the answer, may use the old refresh token again
REFRESH_GRACE = timedelta(minutes=1)
# Refresh tokens are always given out, and there is nothing else to ask for: the person chooses the level
SCOPE = "offline_access"

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
# Google requires the refresh token to stay the same, although the standard says to replace it:
# https://developers.google.com/connected-apps/mcp/oauth
KEEPS_REFRESH_TOKEN = {f"oauth-redirect{kind}.googleusercontent.com" for kind in ("", "-sandbox", "-test")}

# Anyone can register a program, so those that nobody has allowed must not pile up
UNAPPROVED_LIFETIME = timedelta(days=30)
UNAPPROVED_MAX = 500


class OAuthError(Exception):
    """An error for the program, in the words of RFC 6749."""

    def __init__(self, error: str, description: str, status_code: int = 400):
        super().__init__(description)
        self.error = error
        self.description = description
        self.status_code = status_code


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _settings(db: Session) -> AISettings | None:
    return db.query(AISettings).filter(AISettings.id == 1).first()


def is_on(db: Session) -> bool:
    """Off until an administrator turns it on, since anyone can register a program and send a link to the page
    where it is let in."""
    row = _settings(db)
    return bool(row and row.programs_may_sign_in)


def turn(db: Session, on: bool, person: User) -> None:
    """Programs that are let in already stop while it is off, and work again when it is turned on."""
    row = _settings(db)
    if row is None:
        row = AISettings(id=1)
        db.add(row)
    row.programs_may_sign_in, row.updated_by = on, person.id
    db.commit()


def issuer() -> str | None:
    """The address people open Reknir at, or None when nobody can sign in there.

    A login sent without https can be read on the way, so the standard only allows that
    on the computer itself.
    """
    url = urlsplit(settings.app_url.strip().rstrip("/"))
    if url.path or not (url.scheme == "https" or (url.scheme == "http" and url.hostname in LOOPBACK)):
        return None
    return f"{url.scheme}://{url.netloc.lower()}"


def resource(base: str) -> str:
    """The MCP server, which is what the program signs in to."""
    return f"{base}/mcp"


# --- 1. the program introduces itself --------------------------------------------------------------------------------


def _valid_redirect(uri: str) -> bool:
    """https, or a program on the person's own computer. Never javascript: or an address that hides where it goes."""
    try:
        url = urlsplit(uri)
        host = url.hostname or ""
        _ = url.port
    except ValueError:
        return False
    if len(uri) > 2000 or not uri.isascii() or not uri.isprintable() or " " in uri or "\\" in uri:
        return False
    if not host or url.username is not None or url.fragment:
        return False
    return url.scheme == "https" or (url.scheme == "http" and host in LOOPBACK)


def register(db: Session, data: ClientRegistration) -> tuple[OAuthClient, str, str | None]:
    """Returns the program, how it proves who it is, and its secret if it asked for one."""
    if not all(_valid_redirect(uri) for uri in data.redirect_uris):
        raise OAuthError("invalid_redirect_uri", "redirect_uris must be https, or http on localhost")
    name = data.client_name if isinstance(data.client_name, str) else ""
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split())[:100]
    method = data.token_endpoint_auth_method
    if method not in ("client_secret_basic", "client_secret_post"):
        method = "none"
    secret = secrets.token_urlsafe(32) if method != "none" else None

    _remove_unapproved(db)
    client = OAuthClient(
        id=secrets.token_urlsafe(24),
        name=name or urlsplit(data.redirect_uris[0]).hostname,
        redirect_uris=json.dumps(data.redirect_uris),
        secret_hash=_hash(secret) if secret else None,
        created_at=datetime.utcnow(),
    )
    db.add(client)
    db.commit()
    return client, method, secret


def _remove_unapproved(db: Session) -> None:
    unapproved = db.query(OAuthClient).filter(OAuthClient.approved_at.is_(None))
    unapproved.filter(OAuthClient.created_at < datetime.utcnow() - UNAPPROVED_LIFETIME).delete(
        synchronize_session=False
    )
    newest = select(OAuthClient.id).where(OAuthClient.approved_at.is_(None))
    newest = newest.order_by(OAuthClient.created_at.desc()).limit(UNAPPROVED_MAX - 1)
    unapproved.filter(OAuthClient.id.not_in(newest)).delete(synchronize_session=False)


# --- 2. the person decides -------------------------------------------------------------------------------------------


def _without_port(uri: str) -> tuple | None:
    """For programs on the person's computer, which use whichever port is free."""
    url = urlsplit(uri)
    return (url.hostname, url.path, url.query) if url.scheme == "http" and url.hostname in LOOPBACK else None


def _refuse(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def check_request(db: Session, request: AuthorizeRequest, base: str) -> tuple[OAuthClient, str]:
    """The program and the address to answer.

    What is wrong is shown to the person. It is never sent on to the address in the
    request, since anyone can make up a program and a link to this page.
    """
    client = db.get(OAuthClient, request.client_id)
    if client is None:
        raise _refuse("Reknir känner inte igen programmet. Ta bort Reknir i AI-programmet och lägg till det på nytt.")
    registered = json.loads(client.redirect_uris)
    redirect_uri = request.redirect_uri or (registered[0] if len(registered) == 1 else "")
    local = _without_port(redirect_uri) if _valid_redirect(redirect_uri) else None
    if redirect_uri not in registered and (local is None or local not in [_without_port(uri) for uri in registered]):
        raise _refuse(f"{client.name} vill få svaret till en annan adress än den som programmet har angett.")
    if request.response_type != "code":
        raise _refuse(f"{client.name} ansluter på ett sätt som Reknir inte stödjer (response_type).")
    if request.code_challenge_method != "S256" or not 43 <= len(request.code_challenge) <= 128:
        raise _refuse(f"{client.name} ansluter på ett sätt som inte är säkert nog (PKCE med S256 saknas).")
    if not _is_ours(request.resource, base):
        raise _refuse(f"{client.name} vill ansluta till {request.resource}. Adressen ska vara {resource(base)}.")
    return client, redirect_uri


def _is_ours(wanted: str | None, base: str) -> bool:
    return not wanted or wanted.rstrip("/") == resource(base)


def host_of(redirect_uri: str) -> str:
    return urlsplit(redirect_uri).hostname


def connected_account(db: Session, owner_id: int, client: OAuthClient, host: str) -> User | None:
    """The account of the same program from when the person let it in before.

    Programs often register anew each time they connect, so it is known by its name and
    by where the answer goes.
    """
    return (
        db.query(User)
        .filter(
            User.is_service_account.is_(True),
            User.is_active.is_(True),
            User.owner_id == owner_id,
            User.full_name == client.name,
            User.oauth_host == host,
        )
        .order_by(User.id)
        .first()
    )


def _answer(redirect_uri: str, state: str | None, base: str, **fields: str) -> str:
    """The address to send the person back to, with the answer and who it is from (RFC 9207)."""
    url = urlsplit(redirect_uri)
    query = parse_qsl(url.query, keep_blank_values=True) + list(fields.items())
    if state is not None:
        query.append(("state", state))
    return urlunsplit(url._replace(query=urlencode([*query, ("iss", base)])))


def refuse(db: Session, decision: AuthorizeDecision, base: str) -> str:
    _, redirect_uri = check_request(db, decision, base)
    return _answer(redirect_uri, decision.state, base, error="access_denied")


def allow(db: Session, person: User, decision: AuthorizeDecision, base: str) -> str:
    client, redirect_uri = check_request(db, decision, base)
    chosen = set(decision.company_ids)
    if not chosen or db.query(Company).filter(Company.id.in_(chosen)).count() != len(chosen):
        raise _refuse("Välj minst ett företag.")

    now = datetime.utcnow()
    _remove_unfinished(db, now)
    code = secrets.token_urlsafe(32)
    db.add(
        OAuthGrant(
            client_id=client.id,
            owner_id=person.id,
            access_level=decision.access_level,
            company_ids=json.dumps(sorted(chosen)),
            code_hash=_hash(code),
            code_challenge=decision.code_challenge,
            code_expires_at=now + CODE_LIFETIME,
            redirect_uri=redirect_uri,
            created_at=now,
        )
    )
    client.approved_at = client.approved_at or now
    db.commit()
    return _answer(redirect_uri, decision.state, base, code=code)


def _remove_unfinished(db: Session, now: datetime) -> None:
    """Forget logins that were never finished or whose tokens have all expired."""
    alive = select(OAuthToken.grant_id).where(OAuthToken.expires_at > now)
    over = db.query(OAuthGrant.id).filter(OAuthGrant.code_expires_at < now, OAuthGrant.id.not_in(alive))
    for (grant_id,) in over.all():
        _end(db, grant_id)


def _end(db: Session, grant_id: int) -> None:
    db.query(OAuthToken).filter(OAuthToken.grant_id == grant_id).delete(synchronize_session=False)
    db.query(OAuthGrant).filter(OAuthGrant.id == grant_id).delete(synchronize_session=False)


# --- 3. the program gets its tokens ----------------------------------------------------------------------------------


def authenticate_client(db: Session, client_id: str | None, secret: str | None) -> OAuthClient:
    client = db.get(OAuthClient, client_id) if client_id else None
    if client is None:
        raise OAuthError("invalid_client", "Unknown client_id, register again", 401)
    if client.secret_hash and not secrets.compare_digest(client.secret_hash, _hash(secret or "")):
        raise OAuthError("invalid_client", "Wrong client_secret", 401)
    return client


def exchange_code(
    db: Session, client: OAuthClient, code: str, verifier: str, redirect_uri: str | None, wanted: str | None, base: str
) -> dict:
    grant = db.query(OAuthGrant).filter(OAuthGrant.code_hash == _hash(code)).with_for_update().first()
    if grant is None or grant.client_id != client.id:
        raise OAuthError("invalid_grant", "Unknown code")
    if grant.account_id is not None:
        # Someone else may have it, so what was given out for it stops working too
        _end(db, grant.id)
        db.commit()
        raise OAuthError("invalid_grant", "The code has already been used")
    if grant.code_expires_at < datetime.utcnow():
        raise OAuthError("invalid_grant", "The code has expired")
    if redirect_uri and redirect_uri != grant.redirect_uri:
        raise OAuthError("invalid_grant", "redirect_uri is not the one the code was sent to")
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    if not secrets.compare_digest(digest.encode(), grant.code_challenge.encode()):
        raise OAuthError("invalid_grant", "Wrong code_verifier")
    if not _is_ours(wanted, base):
        raise OAuthError("invalid_target", f"resource should be {resource(base)}")
    if not (grant.owner.is_active and grant.owner.is_admin):
        raise OAuthError("invalid_grant", "The person who allowed the connection no longer may")

    audit_service.current_user_email.set(grant.owner.email)
    grant.account_id = _connect(db, grant).id
    tokens = {**_new_access_token(db, grant), "refresh_token": _new_token(db, grant, "refresh")}
    db.commit()
    return tokens


def _connect(db: Session, grant: OAuthGrant) -> User:
    """The service account, with the companies and the level that the person chose."""
    host = host_of(grant.redirect_uri)
    account = connected_account(db, grant.owner_id, grant.client, host)
    if account is None:
        account = new_service_account(grant.client.name, grant.owner_id, grant.access_level)
        account.oauth_host = host
        db.add(account)
        db.flush()
    account.access_level = grant.access_level

    chosen = {
        company_id for (company_id,) in db.query(Company.id).filter(Company.id.in_(json.loads(grant.company_ids)))
    }
    for access in list(account.company_access):
        if access.company_id not in chosen:
            account.company_access.remove(access)
    for company_id in sorted(chosen - set(account.company_ids)):
        account.company_access.append(CompanyUser(company_id=company_id, created_by=grant.owner_id))
    return account


def refresh(db: Session, client: OAuthClient, refresh_token: str) -> dict:
    now = datetime.utcnow()
    token = (
        db.query(OAuthToken)
        .filter(OAuthToken.token_hash == _hash(refresh_token), OAuthToken.kind == "refresh")
        .with_for_update()
        .first()
    )
    grant = token.grant if token else None
    if grant is None or grant.client_id != client.id or token.expires_at < now or not _is_open(grant):
        raise OAuthError("invalid_grant", "The refresh token does not work any more, sign in again")
    if token.used_at and now - token.used_at > REFRESH_GRACE:
        _end(db, grant.id)
        db.commit()
        raise OAuthError("invalid_grant", "The refresh token has already been used, sign in again")

    db.query(OAuthToken).filter(OAuthToken.grant_id == grant.id, OAuthToken.expires_at < now).delete(
        synchronize_session=False
    )
    tokens = _new_access_token(db, grant)
    # A program with a secret has to show it, so its token is of no use to anyone else
    if client.secret_hash or host_of(grant.redirect_uri) in KEEPS_REFRESH_TOKEN:
        token.expires_at = now + REFRESH_LIFETIME
        tokens["refresh_token"] = refresh_token
    else:
        token.used_at = token.used_at or now
        tokens["refresh_token"] = _new_token(db, grant, "refresh")
    db.commit()
    return tokens


def _is_open(grant: OAuthGrant) -> bool:
    """The account has to be active, and the person who let the program in still an administrator."""
    return bool(grant.account and grant.account.is_active and grant.owner.may_have_programs)


def _new_token(db: Session, grant: OAuthGrant, kind: str) -> str:
    prefix, lifetime = {
        "access": (ACCESS_TOKEN_PREFIX, ACCESS_LIFETIME),
        "refresh": (REFRESH_TOKEN_PREFIX, REFRESH_LIFETIME),
    }[kind]
    token = prefix + secrets.token_urlsafe(32)
    db.add(OAuthToken(grant_id=grant.id, kind=kind, token_hash=_hash(token), expires_at=datetime.utcnow() + lifetime))
    return token


def _new_access_token(db: Session, grant: OAuthGrant) -> dict:
    return {
        "access_token": _new_token(db, grant, "access"),
        "token_type": "Bearer",
        "expires_in": int(ACCESS_LIFETIME.total_seconds()),
        "scope": SCOPE,
    }


def find_by_access_token(db: Session, access_token: str) -> User | None:
    """The service account of a program that has signed in."""
    if not is_on(db):
        return None
    token = (
        db.query(OAuthToken)
        .filter(
            OAuthToken.token_hash == _hash(access_token),
            OAuthToken.kind == "access",
            OAuthToken.expires_at > datetime.utcnow(),
        )
        .first()
    )
    return token.grant.account if token and _is_open(token.grant) else None
