"""AI programs that sign in instead of using a key: the whole way through, and what must not work."""

import base64
import hashlib
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from app.config import settings
from app.models.ai_assistant import AISettings
from app.models.compliance import AuditLog
from app.models.oauth import OAuthClient, OAuthGrant, OAuthToken
from app.models.user import CompanyUser, User
from app.services import oauth_service
from app.services.auth_service import generate_api_key, hash_api_key

BASE = "https://bok.example.com"
CALLBACK = "https://chatgpt.com/connector/oauth/abc"
VERIFIER = "v" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()


class Program:
    """An AI program, and the person in front of it."""

    def __init__(self, client, person, callback=CALLBACK, name="ChatGPT", method="none"):
        self.http, self.person, self.callback, self.method = client, person, callback, method
        body = {"client_name": name, "redirect_uris": [callback], "token_endpoint_auth_method": method}
        self.registered = client.post("/api/oauth/register", json=body).json()
        self.id = self.registered["client_id"]

    def request(self, **changes):
        query = {
            "client_id": self.id,
            "redirect_uri": self.callback,
            "response_type": "code",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "resource": f"{BASE}/mcp",
            "state": "a b&c",
        }
        return {k: v for k, v in {**query, **changes}.items() if v is not None}

    def look(self, **changes):
        return self.http.get("/api/oauth/authorize", params=self.request(**changes), headers=self.person)

    def decide(self, *company_ids, allow=True, level="propose", **changes):
        body = {**self.request(**changes), "allow": allow, "company_ids": company_ids, "access_level": level}
        return self.http.post("/api/oauth/authorize", json=body, headers=self.person)

    def code(self, *company_ids, **kwargs):
        response = self.decide(*company_ids, **kwargs)
        assert response.status_code == 200, response.text
        return parse_qs(urlsplit(response.json()["redirect_to"]).query)["code"][0]

    def token(self, auth=None, **form):
        if self.method == "client_secret_post":
            form = {"client_secret": self.registered["client_secret"], **form}
        return self.http.post("/api/oauth/token", data={"client_id": self.id, **form}, auth=auth)

    def exchange(self, code, **changes):
        form = {"grant_type": "authorization_code", "code": code, "code_verifier": VERIFIER}
        return self.token(**{**form, "redirect_uri": self.callback, **changes})

    def refresh(self, refresh_token, **changes):
        return self.token(**{"grant_type": "refresh_token", "refresh_token": refresh_token, **changes})

    def connect(self, *company_ids, **kwargs):
        response = self.exchange(self.code(*company_ids, **kwargs))
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture(autouse=True)
def turned_on(monkeypatch, db_session):
    monkeypatch.setattr(settings, "app_url", BASE + "/")
    db_session.add(AISettings(id=1, programs_may_sign_in=True))
    db_session.commit()


@pytest.fixture
def program(client, admin_auth_headers):
    return lambda **kwargs: Program(client, admin_auth_headers, **kwargs)


@pytest.fixture
def reads(client, test_company):
    """The status when the books are read with a token."""

    def read(tokens, company=test_company):
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        return client.get("/api/customers/", params={"company_id": company.id}, headers=headers).status_code

    return read


def _error(response, status=400):
    assert response.status_code == status, response.text
    return response.json()["error"]


# --- the way in ---


def test_the_metadata_leads_to_the_login(client):
    resource = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource == client.get("/.well-known/oauth-protected-resource").json()
    assert resource["resource"] == f"{BASE}/mcp"
    server = client.get("/.well-known/oauth-authorization-server").json()
    # Programs compare these letter by letter
    assert resource["authorization_servers"] == [server["issuer"]] == [BASE]
    assert server["code_challenge_methods_supported"] == ["S256"] and server["registration_endpoint"]


@pytest.mark.parametrize("url", ["", "http://192.168.1.10:8080", "https://example.com/reknir", "bok.example.com"])
def test_nobody_signs_in_without_https(client, program, monkeypatch, url):
    known = program()
    monkeypatch.setattr(settings, "app_url", url)
    assert client.get("/.well-known/oauth-protected-resource/mcp").status_code == 404
    assert client.get("/.well-known/oauth-authorization-server").status_code == 404
    assert client.post("/api/oauth/register", json={"redirect_uris": [CALLBACK]}).status_code == 404
    assert known.look().status_code == 404 and known.token().status_code == 404


def test_nobody_signs_in_until_it_is_turned_on(client, db_session, admin_auth_headers):
    db_session.query(AISettings).delete()
    db_session.commit()
    url = "/api/oauth/settings"
    assert client.get(url, headers=admin_auth_headers).json() == {"enabled": False, "possible": True}
    assert client.get("/.well-known/oauth-protected-resource/mcp").status_code == 404
    assert client.get("/.well-known/oauth-authorization-server").status_code == 404
    assert client.post("/api/oauth/register", json={"redirect_uris": [CALLBACK]}).status_code == 404
    assert client.put(url, json={"enabled": True}, headers=admin_auth_headers).json()["enabled"] is True
    assert client.get("/.well-known/oauth-authorization-server").status_code == 200


def test_turning_it_off_stops_programs_until_it_is_on_again(
    client, program, test_company, db_session, admin_auth_headers, reads
):
    app = program()
    code, tokens = app.code(test_company.id), app.connect(test_company.id)
    key = generate_api_key()
    db_session.add(
        User(
            email="skript@service.local",
            hashed_password="x",
            full_name="Skript",
            is_service_account=True,
            api_key_hash=hash_api_key(key),
            company_access=[CompanyUser(company_id=test_company.id)],
        )
    )
    db_session.commit()

    def turn(on):
        response = client.put("/api/oauth/settings", json={"enabled": on}, headers=admin_auth_headers)
        assert response.status_code == 200, response.text

    turn(False)
    assert reads(tokens) == 401 and app.refresh(tokens["refresh_token"]).status_code == 404
    assert app.exchange(code).status_code == 404
    assert app.look().status_code == 404 and "avstängd" in app.look().json()["detail"]
    assert reads({"access_token": key}) == 200  # a key is something else
    turn(True)
    assert reads(tokens) == 200 and app.refresh(tokens["refresh_token"]).status_code == 200


def test_only_an_administrator_turns_it_on(client, program, test_company, auth_headers):
    tokens = program().connect(test_company.id)
    for headers in ({}, auth_headers, {"Authorization": f"Bearer {tokens['access_token']}"}):
        for response in (
            client.get("/api/oauth/settings", headers=headers),
            client.put("/api/oauth/settings", json={"enabled": True}, headers=headers),
        ):
            assert response.status_code == (403 if headers else 401), response.text


def test_this_computer_needs_no_https(client, monkeypatch):
    monkeypatch.setattr(settings, "app_url", "http://localhost:8080")
    assert client.get("/.well-known/oauth-protected-resource").json()["resource"] == "http://localhost:8080/mcp"


def test_a_program_signs_in_and_gets_what_the_person_chose(client, db_session, factory, test_company, program, reads):
    other = factory.create_company(name="Annat AB")
    app = program()
    assert app.look().json() == {
        "client_name": "ChatGPT",
        "host": "chatgpt.com",
        "is_this_computer": False,
        "current": None,
    }
    answer = urlsplit(app.decide(test_company.id).json()["redirect_to"])
    query = parse_qs(answer.query)
    assert answer._replace(query="").geturl() == CALLBACK
    assert query["state"] == ["a b&c"] and query["iss"] == [BASE]
    assert db_session.query(User).filter(User.is_service_account).count() == 0  # not until the program comes for it

    response = app.exchange(query["code"][0], resource=f"{BASE}/mcp")
    tokens = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600 and tokens["refresh_token"]
    assert reads(tokens) == 200 and reads(tokens, other) == 403

    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert client.get("/api/auth/me", headers=headers).json()["full_name"] == "ChatGPT"
    link = client.post("/api/upload-links/", json={"company_id": test_company.id}, headers=headers)
    assert link.status_code == 201  # may propose
    customer = client.post("/api/customers/", json={"company_id": test_company.id, "name": "Ny"}, headers=headers)
    assert customer.status_code == 403 and "Anslutningen får inte ändra något" in customer.json()["detail"]
    assert client.get("/api/oauth/authorize", params=app.request(), headers=headers).status_code == 403
    assert app.look().json()["current"] == {"access_level": "propose", "company_ids": [test_company.id]}
    # In the log it is the person who let the program in
    logged = db_session.query(AuditLog).filter_by(table_name="users", action="insert").all()
    assert logged[-1].user_email == "admin@example.com"


def test_saying_no_gives_nothing(program, test_company, db_session):
    answer = parse_qs(urlsplit(program().decide(test_company.id, allow=False).json()["redirect_to"]).query)
    assert answer == {"error": ["access_denied"], "state": ["a b&c"], "iss": [BASE]}
    assert db_session.query(OAuthGrant).count() == 0


def test_only_an_administrator_decides(client, program, auth_headers, test_company):
    app = program()
    app.person = auth_headers
    assert app.look().status_code == 403 and app.decide(test_company.id).status_code == 403
    app.person = {}
    assert app.look().status_code == 401 and app.decide(test_company.id).status_code == 401


def test_never_full_access_and_always_a_company(program, test_company, client, admin_auth_headers, db_session):
    app = program()
    assert app.decide(test_company.id, level="full").status_code == 422
    assert app.decide().status_code == 400 and app.decide(test_company.id, 999).status_code == 400
    app.connect(test_company.id)
    account = db_session.query(User).filter(User.is_service_account).one()
    url = f"/api/auth/service-accounts/{account.id}"
    assert client.patch(url, json={"access_level": "full"}, headers=admin_auth_headers).status_code == 400
    assert client.post(f"{url}/rotate-key", headers=admin_auth_headers).status_code == 400
    assert client.patch(url, json={"access_level": "read"}, headers=admin_auth_headers).json()["oauth_host"]


# --- the same program again ---


def test_the_same_program_keeps_its_account(program, test_company, factory, db_session, reads):
    """Programs register anew when they connect again. That is not a new row under Användare each time."""
    other = factory.create_company(name="Annat AB")
    first = program().connect(test_company.id, level="propose")
    again = program()
    assert again.look().json()["current"]["company_ids"] == [test_company.id]
    second = again.connect(other.id, level="read")
    account = db_session.query(User).filter(User.is_service_account).one()
    assert account.access_level == "read" and account.company_ids == [other.id]
    assert reads(first) == reads(second) == 403 and reads(second, other) == 200

    # The name is only what the program says. Another address is another program.
    fake = program(callback="https://evil.example/cb")
    assert fake.look().json()["host"] == "evil.example" and fake.look().json()["current"] is None
    fake.connect(test_company.id)
    assert db_session.query(User).filter(User.is_service_account).count() == 2


def test_stopping_the_account_stops_the_program(client, program, test_company, db_session, admin_auth_headers, reads):
    app = program()
    tokens = app.connect(test_company.id)
    account = db_session.query(User).filter(User.is_service_account).one()
    client.delete(f"/api/auth/service-accounts/{account.id}", headers=admin_auth_headers)
    assert reads(tokens) == 401 and _error(app.refresh(tokens["refresh_token"])) == "invalid_grant"
    # Letting it in again does not wake the stopped account and its old tokens
    assert reads(app.connect(test_company.id)) == 200 and reads(tokens) == 401


@pytest.mark.parametrize("lost", ["is_active", "is_admin"])
def test_the_program_stops_with_the_person_who_let_it_in(program, test_company, admin_user, db_session, reads, lost):
    app = program()
    code, tokens = app.code(test_company.id), app.connect(test_company.id)
    setattr(admin_user, lost, False)
    db_session.commit()
    assert reads(tokens) == 401 and _error(app.refresh(tokens["refresh_token"])) == "invalid_grant"
    assert _error(app.exchange(code)) == "invalid_grant"


# --- what must not work ---


@pytest.mark.parametrize(
    "uri",
    [
        "http://chatgpt.com/cb",
        "javascript:alert(1)//localhost",
        "https://chatgpt.com@evil.example/cb",
        "https://chatgpt.com/cb#x",
        "https://chatgpt.com\\@evil.example/",
        "https://chаtgpt.com/cb",  # with a Cyrillic а
        "http://localhost.evil.example/cb",
        "https:///cb",
        "https://x:y/",
        "",
    ],
)
def test_unsafe_addresses_cannot_be_registered(client, uri):
    response = client.post("/api/oauth/register", json={"redirect_uris": [CALLBACK, uri]})
    assert _error(response) == "invalid_redirect_uri"


@pytest.mark.parametrize("body", ["nope", "[]", "{}", '{"redirect_uris": []}', '{"redirect_uris": "https://x"}'])
def test_a_registration_that_makes_no_sense(client, body):
    assert _error(client.post("/api/oauth/register", content=body)) == "invalid_client_metadata"


def test_names_are_cleaned(program):
    assert program(name="Chat\u202eGPT\n\n  x" + "y" * 200).registered["client_name"].startswith("Chat GPT xyy")
    assert len(program(name="y" * 200).registered["client_name"]) == 100
    assert program(name=None).registered["client_name"] == "chatgpt.com"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"client_id": "x"}, "känner inte igen"),
        ({"redirect_uri": "https://evil.example/cb"}, "annan adress"),
        ({"redirect_uri": CALLBACK + "/x"}, "annan adress"),
        ({"response_type": "token"}, "response_type"),
        ({"code_challenge": None}, "PKCE"),
        ({"code_challenge_method": "plain"}, "PKCE"),
        ({"resource": "https://other.example/mcp"}, "Adressen ska vara https://bok.example.com/mcp"),
    ],
)
def test_a_wrong_request_is_shown_and_not_sent_on(program, test_company, changes, expected):
    app = program()
    for response in (app.look(**changes), app.decide(test_company.id, **changes), app.decide(allow=False, **changes)):
        assert response.status_code == 400 and expected in response.json()["detail"], response.text


def test_what_older_programs_leave_out(program, test_company):
    app = program()
    code = app.code(test_company.id, resource=None, redirect_uri=None, state=None)
    assert app.exchange(code, redirect_uri=None).status_code == 200


def test_programs_on_this_computer_use_any_port(program, test_company):
    app = program(callback="http://127.0.0.1:1111/callback", name="Codex")
    app.callback = "http://127.0.0.1:2222/callback"
    assert app.look().json()["is_this_computer"] is True
    assert app.connect(test_company.id)
    for wrong in ("http://127.0.0.1:2222/other", "http://localhost:1111/callback", "https://127.0.0.1:1111/callback"):
        assert app.look(redirect_uri=wrong).status_code == 400


def test_a_code_is_only_good_for_its_own_program(program, test_company, db_session):
    app, other = program(), program(callback="https://evil.example/cb", name="Annan")
    code = app.code(test_company.id)
    assert _error(other.exchange(code, redirect_uri=CALLBACK)) == "invalid_grant"
    assert _error(app.exchange(code, code_verifier="w" * 50)) == "invalid_grant"
    assert _error(app.exchange(code, code_verifier="å")) == "invalid_grant"
    assert _error(app.exchange(code, redirect_uri="https://evil.example/cb")) == "invalid_grant"
    assert _error(app.exchange(code, resource="https://other.example/mcp")) == "invalid_target"
    assert _error(app.exchange(code, client_id="x"), 401) == "invalid_client"
    assert _error(app.exchange("x")) == "invalid_grant"
    assert _error(app.token(grant_type="password")) == "unsupported_grant_type"
    assert app.exchange(code).status_code == 200


def test_a_code_works_once_and_for_a_short_time(program, test_company, db_session, reads):
    app = program()
    code = app.code(test_company.id)
    tokens = app.exchange(code).json()
    assert reads(tokens) == 200
    assert _error(app.exchange(code)) == "invalid_grant"
    assert reads(tokens) == 401  # someone else may have had the code

    old = app.code(test_company.id)
    db_session.query(OAuthGrant).update({OAuthGrant.code_expires_at: datetime.utcnow() - timedelta(seconds=1)})
    db_session.commit()
    assert _error(app.exchange(old)) == "invalid_grant"


def test_secrets_are_checked_when_a_program_has_one(program, test_company):
    app = program(method="client_secret_post")
    code = app.code(test_company.id)
    assert _error(app.exchange(code, client_secret="wrong"), 401) == "invalid_client"
    assert _error(app.exchange(code, client_secret=""), 401) == "invalid_client"
    tokens = app.exchange(code).json()
    assert app.refresh(tokens["refresh_token"]).json()["refresh_token"] == tokens["refresh_token"]  # stays the same

    basic = program(method="client_secret_basic")
    login = (basic.id, basic.registered["client_secret"])
    code = basic.code(test_company.id)
    assert _error(basic.exchange(code), 401) == "invalid_client"
    assert basic.exchange(code, client_id=None, auth=login).status_code == 200


# --- staying signed in ---


def _later(db_session, **ago):
    """Move the time of everything back."""
    for token in db_session.query(OAuthToken):
        token.expires_at -= timedelta(**ago)
        token.used_at = token.used_at and token.used_at - timedelta(**ago)
    db_session.commit()


def test_tokens_are_replaced(program, test_company, db_session, reads):
    app = program()
    tokens = app.connect(test_company.id)
    _later(db_session, hours=2)
    assert reads(tokens) == 401
    new = app.refresh(tokens["refresh_token"]).json()
    assert reads(new) == 200 and new["refresh_token"] != tokens["refresh_token"]
    # Two requests at once, or an answer that got lost
    assert reads(app.refresh(tokens["refresh_token"]).json()) == 200

    # Later on it can only be somebody who has copied it: then nobody gets in
    _later(db_session, minutes=5)
    assert _error(app.refresh(tokens["refresh_token"])) == "invalid_grant"
    assert reads(new) == 401 and _error(app.refresh(new["refresh_token"])) == "invalid_grant"


def test_a_refresh_token_belongs_to_one_program_and_runs_out(program, test_company, db_session, reads):
    app = program()
    tokens = app.connect(test_company.id)
    assert _error(program().refresh(tokens["refresh_token"])) == "invalid_grant"
    assert _error(app.refresh(tokens["access_token"])) == "invalid_grant"
    assert reads({"access_token": tokens["refresh_token"]}) == 401
    _later(db_session, days=91)
    assert _error(app.refresh(tokens["refresh_token"])) == "invalid_grant"


def test_google_gets_to_keep_its_refresh_token(program, test_company, db_session):
    app = program(callback="https://oauth-redirect.googleusercontent.com/r/x", name="Gemini")
    tokens = app.connect(test_company.id)
    _later(db_session, days=60)
    assert app.refresh(tokens["refresh_token"]).json()["refresh_token"] == tokens["refresh_token"]
    _later(db_session, days=60)  # 90 days from the last time, not from the first
    assert app.refresh(tokens["refresh_token"]).status_code == 200


# --- what is left behind ---


def test_nothing_that_opens_the_books_is_stored(program, test_company, db_session):
    app = program(method="client_secret_post")
    code = app.code(test_company.id)
    tokens = app.exchange(code).json()
    stored = " ".join(
        str(value)
        for table in (OAuthClient, OAuthGrant, OAuthToken)
        for row in db_session.query(table)
        for value in vars(row).values()
    )
    for secret in (code, tokens["access_token"], tokens["refresh_token"], app.registered["client_secret"]):
        assert secret not in stored


def test_what_is_over_is_cleaned_up(program, test_company, db_session, monkeypatch):
    monkeypatch.setattr(oauth_service, "UNAPPROVED_MAX", 3)
    kept = program(name="Godkänd")
    kept.connect(test_company.id)
    for number in range(5):
        program(name=f"Skräp {number}")
    names = {row.name for row in db_session.query(OAuthClient)}
    assert names == {"Godkänd", "Skräp 2", "Skräp 3", "Skräp 4"}

    old = datetime.utcnow() - timedelta(days=200)
    db_session.query(OAuthClient).update({OAuthClient.created_at: old})
    db_session.query(OAuthGrant).update({OAuthGrant.code_expires_at: old})
    db_session.query(OAuthToken).update({OAuthToken.expires_at: old})
    db_session.commit()
    program(name="Ny")
    assert {row.name for row in db_session.query(OAuthClient)} == {"Godkänd", "Ny"}
    kept.code(test_company.id)  # still known, so the person can let it in again
    assert db_session.query(OAuthGrant).count() == 1 and db_session.query(OAuthToken).count() == 0
