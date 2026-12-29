"""API keys: how they are accepted and what each access level allows."""

import re
from datetime import datetime, timedelta

import pytest
from fastapi.routing import APIRoute

from app.dependencies import PROPOSING, get_current_user
from app.main import app
from app.models.company import Company
from app.models.compliance import AuditLog
from app.models.customer import Customer
from app.models.invitation import Invitation
from app.models.user import CompanyUser, User
from app.services import auth_service
from tests.routers.test_access_control import _dependency_calls


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture
def make_key(client, admin_auth_headers, db_session):
    """Create a service account in the API and give it access to a company. Returns the id and the headers."""

    def make(company=None, **body):
        response = client.post(
            "/api/auth/service-accounts", json={"full_name": "Claude", **body}, headers=admin_auth_headers
        )
        assert response.status_code == 201, response.text
        account = response.json()
        if company:
            db_session.add(CompanyUser(user_id=account["id"], company_id=company.id))
            db_session.commit()
        return account["id"], _bearer(account["api_key"])

    return make


def _customers(client, company, headers):
    return client.get("/api/customers/", params={"company_id": company.id}, headers=headers).status_code


def _add_customer(client, company, headers):
    return client.post("/api/customers/", json={"company_id": company.id, "name": "Ny"}, headers=headers).status_code


# --- Keys ---


def test_key_works_directly_for_its_companies(client, test_company, factory, make_key):
    other = factory.create_company(name="Annat AB")
    _, headers = make_key(test_company)
    assert _customers(client, test_company, headers) == 200
    assert _customers(client, other, headers) == 403
    assert _customers(client, test_company, _bearer("rknr_" + "0" * 64)) == 401


def test_key_can_ask_who_it_is(client, make_key):
    """The MCP server checks a key this way when an AI connects."""
    account_id, headers = make_key()
    response = client.get("/api/auth/me", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["id"] == account_id and response.json()["is_service_account"] is True


def test_deactivated_and_rotated_keys_stop_at_once(client, test_company, make_key, admin_auth_headers):
    account_id, headers = make_key(test_company)
    url = f"/api/auth/service-accounts/{account_id}"
    new_key = client.post(f"{url}/rotate-key", headers=admin_auth_headers).json()["api_key"]
    assert _customers(client, test_company, headers) == 401
    assert _customers(client, test_company, _bearer(new_key)) == 200
    assert client.delete(url, headers=admin_auth_headers).status_code == 204
    assert _customers(client, test_company, _bearer(new_key)) == 401


@pytest.mark.parametrize("lost", ["is_active", "is_admin"])
def test_a_key_stops_with_the_administrator_who_made_it(client, test_company, make_key, admin_user, db_session, lost):
    _, headers = make_key(test_company)
    exchanged = client.post("/api/auth/token/api-key", json={"api_key": headers["Authorization"].split()[1]}).json()
    both = (headers, _bearer(exchanged["access_token"]))
    assert [_customers(client, test_company, h) for h in both] == [200, 200]
    setattr(admin_user, lost, False)
    db_session.commit()
    assert [_customers(client, test_company, h) for h in both] == [401, 401]
    setattr(admin_user, lost, True)
    db_session.commit()
    assert [_customers(client, test_company, h) for h in both] == [200, 200]


def test_a_key_without_an_owner_still_works(client, test_company, make_key, db_session):
    account_id, headers = make_key(test_company)
    db_session.get(User, account_id).owner_id = None
    db_session.commit()
    assert _customers(client, test_company, headers) == 200


def test_key_is_not_stored_in_plain_text(db_session, make_key):
    account_id, headers = make_key()
    key = headers["Authorization"].removeprefix("Bearer ")
    stored = db_session.get(User, account_id).api_key_hash
    assert key not in stored
    # the stored value cannot be used as a key
    assert auth_service.find_by_api_key(db_session, stored) is None


def test_old_bcrypt_key_works_through_the_exchange(client, db_session, test_company, make_key):
    account_id, _ = make_key(test_company, access_level="read")
    old_key = auth_service.generate_api_key()
    account = db_session.get(User, account_id)
    account.api_key_hash = auth_service.pwd_context.hash(old_key)
    db_session.commit()

    assert _customers(client, test_company, _bearer(old_key)) == 401  # bcrypt is not tried on every request
    response = client.post("/api/auth/token/api-key", json={"api_key": old_key})
    assert response.status_code == 200
    token = _bearer(response.json()["access_token"])
    assert _customers(client, test_company, token) == 200
    assert _add_customer(client, test_company, token) == 403  # the level applies to the token too
    assert _customers(client, test_company, _bearer(old_key)) == 200  # now stored with SHA-256

    assert client.post("/api/auth/token/api-key", json={"api_key": "rknr_" + "0" * 64}).status_code == 401


def test_last_used(client, db_session, test_company, make_key, admin_auth_headers):
    account_id, headers = make_key(test_company)

    def listed():
        accounts = client.get("/api/auth/service-accounts", headers=admin_auth_headers).json()
        return next(a for a in accounts if a["id"] == account_id)

    assert listed()["api_key_last_used_at"] is None
    assert listed()["company_ids"] == [test_company.id]
    updated_at = db_session.get(User, account_id).updated_at
    log_entries = db_session.query(AuditLog).count()

    _customers(client, test_company, headers)
    first = listed()["api_key_last_used_at"]
    assert first is not None
    _customers(client, test_company, headers)
    assert listed()["api_key_last_used_at"] == first  # not written on every request

    account = db_session.get(User, account_id)
    account.api_key_last_used_at = datetime.utcnow() - timedelta(hours=1)
    db_session.commit()
    before = listed()["api_key_last_used_at"]
    _customers(client, test_company, headers)
    assert listed()["api_key_last_used_at"] > before

    # reading is not an event in the audit log
    assert db_session.query(AuditLog).filter(AuditLog.summary.contains("last_used")).count() == 0
    assert db_session.get(User, account_id).updated_at >= updated_at
    assert db_session.query(AuditLog).count() - log_entries <= 1  # the change made by this test


# --- Access levels ---


def test_new_keys_can_only_read_unless_told_otherwise(client, make_key, admin_auth_headers):
    make_key()
    make_key(access_level="full")
    accounts = client.get("/api/auth/service-accounts", headers=admin_auth_headers).json()
    assert [a["access_level"] for a in accounts] == ["read", "full"]
    response = client.post(
        "/api/auth/service-accounts", json={"full_name": "X", "access_level": "admin"}, headers=admin_auth_headers
    )
    assert response.status_code == 422


def test_accounts_from_before_the_levels_keep_full_access(db_session):
    db_session.add(User(email="bot@service.local", full_name="Bot", hashed_password="!", is_service_account=True))
    db_session.commit()
    assert db_session.query(User).one().access_level == "full"


def _changing_routes():
    for route in app.routes:
        if isinstance(route, APIRoute) and get_current_user in _dependency_calls(route.dependant):
            for method in route.methods - {"GET", "HEAD", "OPTIONS"}:
                yield method, route.path


@pytest.mark.parametrize("level", ["read", "propose"])
def test_limited_keys_cannot_change_anything(client, test_company, make_key, level):
    _, headers = make_key(test_company, access_level=level)
    routes = list(_changing_routes())
    assert len(routes) > 80 and set(routes) >= PROPOSING
    for method, path in routes:
        if level == "propose" and (method, path) in PROPOSING:
            continue  # see test_proposals.py
        url = re.sub(r"\{[^}]+\}", "1", path)
        response = client.request(method, url, headers=headers)
        assert response.status_code == 403, (method, path, response.status_code)
        # The level is what stops it, and not something further in
        assert re.search("Anslutningen får inte|ot-konto", response.json()["detail"]), (method, path)
    assert _customers(client, test_company, headers) == 200


def test_level_can_be_changed(client, db_session, test_company, make_key, admin_auth_headers, auth_headers):
    account_id, headers = make_key(test_company, access_level="read")
    url = f"/api/auth/service-accounts/{account_id}"
    assert _add_customer(client, test_company, headers) == 403
    assert db_session.query(Customer).count() == 0

    assert client.patch(url, json={"access_level": "full"}, headers=auth_headers).status_code == 403
    assert client.patch(url, json={"access_level": "full"}, headers=headers).status_code == 403
    response = client.patch(url, json={"access_level": "full"}, headers=admin_auth_headers)
    assert (response.status_code, response.json()["access_level"]) == (200, "full")
    assert _add_customer(client, test_company, headers) == 201

    client.patch(url, json={"access_level": "read"}, headers=admin_auth_headers)
    assert _add_customer(client, test_company, headers) == 403


def test_level_is_only_for_service_accounts(client, test_user, admin_auth_headers):
    response = client.patch(
        f"/api/auth/service-accounts/{test_user.id}", json={"access_level": "read"}, headers=admin_auth_headers
    )
    assert response.status_code == 404


def test_no_key_can_delete_a_company(client, db_session, test_company, make_key, admin_auth_headers):
    url = f"/api/companies/{test_company.id}"
    for level in ("read", "propose", "full"):
        _, headers = make_key(test_company, access_level=level)
        assert client.delete(url, headers=headers).status_code == 403
    assert db_session.get(Company, test_company.id) is not None
    assert client.delete(url, headers=admin_auth_headers).status_code == 204


def test_no_key_can_use_invitations(client, db_session, test_company, test_user, make_key, auth_headers):
    """The invitation holds a link that creates a user, who would not have the limits of the key."""
    db_session.add(
        Invitation(
            company_id=test_company.id,
            token="hemlig-inbjudan",
            created_by_user_id=test_user.id,
            expires_at=datetime.utcnow() + timedelta(days=1),
        )
    )
    db_session.commit()
    url = f"/api/invitations/company/{test_company.id}"
    for level in ("read", "propose", "full"):
        _, headers = make_key(test_company, access_level=level)
        response = client.get(url, headers=headers)
        assert response.status_code == 403 and "hemlig" not in response.text
        body = {"company_id": test_company.id, "role": "user"}
        assert client.post("/api/invitations/", json=body, headers=headers).status_code == 403
    assert db_session.query(Invitation).count() == 1
    assert client.get(url, headers=auth_headers).status_code == 200
