"""Every endpoint with company data requires login and access to that company."""

import pytest
from fastapi.routing import APIRoute
from sse_starlette.sse import AppStatus

from app.dependencies import get_current_user
from app.main import app
from app.models.account import Account
from app.models.ai_assistant import AISettings, AIUpload, ChatMessage, ChatSession
from app.models.attachment import Attachment
from app.models.company import Company
from app.models.default_account import DefaultAccount
from app.models.fiscal_year import FiscalYear
from app.models.user import User
from app.routers import ai_assistant
from app.services import ai_chat_service, attachment_service

# The only endpoints that work without login. Add one here only if it has to be public.
PUBLIC_ROUTES = {
    ("GET", "/"),
    ("GET", "/health"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/token/api-key"),
    ("POST", "/api/auth/register"),  # refuses as soon as a user exists
    ("GET", "/api/auth/password-reset/{token}"),
    ("POST", "/api/auth/password-reset/{token}"),
    ("GET", "/api/invitations/validate/{token}"),
    ("POST", "/api/invitations/accept/{token}"),
    ("GET", "/api/upload-links/{token}"),  # the token is the permission: one file, once, within 15 minutes
    ("POST", "/api/upload-links/{token}"),
    # Login for AI programs: they come here before they have any access
    ("GET", "/.well-known/oauth-protected-resource"),
    ("GET", "/.well-known/oauth-protected-resource/mcp"),
    ("GET", "/.well-known/oauth-authorization-server"),
    ("POST", "/api/oauth/register"),
    ("POST", "/api/oauth/token"),
    ("GET", "/api/system/info"),  # tells the frontend whether to show the setup wizard
    ("GET", "/api/companies/bas-accounts"),  # the general BAS chart, no company data
}


def _dependency_calls(dependant):
    yield dependant.call
    for sub in dependant.dependencies:
        yield from _dependency_calls(sub)


def test_only_listed_routes_are_public():
    public = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and get_current_user not in _dependency_calls(route.dependant)
        for method in route.methods
    }
    assert public == PUBLIC_ROUTES


@pytest.fixture
def other_company(db_session, test_company) -> Company:
    """A company the test user has no access to."""
    company = Company(
        name="Other Company AB",
        org_number="556677-8899",
        fiscal_year_start=test_company.fiscal_year_start,
        fiscal_year_end=test_company.fiscal_year_end,
    )
    db_session.add(company)
    db_session.commit()
    return company


# --- Default accounts ---


@pytest.fixture
def mapping(db_session, company_account):
    """Make a default account for a company."""

    def make(company) -> DefaultAccount:
        account = company_account(company)
        default = DefaultAccount(company_id=company.id, account_type="bank", account_id=account.id)
        db_session.add(default)
        db_session.commit()
        return default

    return make


@pytest.fixture
def company_account(db_session):
    def make(company, number=1930) -> Account:
        year = db_session.query(FiscalYear).filter(FiscalYear.company_id == company.id).first()
        if year is None:
            year = FiscalYear(
                company_id=company.id,
                year=2025,
                label="2025",
                start_date=company.fiscal_year_start,
                end_date=company.fiscal_year_end,
            )
            db_session.add(year)
            db_session.flush()
        account = Account(
            company_id=company.id,
            fiscal_year_id=year.id,
            account_number=number,
            name=f"Konto {number}",
            account_type="asset",
        )
        db_session.add(account)
        db_session.commit()
        return account

    return make


def _default_account_requests(client, default, account, headers):
    body = {"company_id": account.company_id, "account_type": "cash", "account_id": account.id}
    url = f"/api/default-accounts/{default.id}"
    return [
        client.post("/api/default-accounts/", json=body, headers=headers),
        client.patch(url, json={"account_id": account.id}, headers=headers),
        client.delete(url, headers=headers),
    ]


def test_default_account_changes_require_login(client, db_session, test_company, mapping, company_account):
    default, account = mapping(test_company), company_account(test_company, 1910)
    original = default.account_id

    responses = _default_account_requests(client, default, account, headers={})

    assert [r.status_code for r in responses] == [401, 401, 401]
    db_session.expire_all()
    assert [d.account_id for d in db_session.query(DefaultAccount)] == [original]


def test_default_account_changes_require_company_access(
    client, db_session, other_company, mapping, company_account, auth_headers
):
    default, account = mapping(other_company), company_account(other_company, 1910)
    original = default.account_id

    responses = _default_account_requests(client, default, account, auth_headers)

    assert [r.status_code for r in responses] == [403, 403, 403]
    db_session.expire_all()
    assert [d.account_id for d in db_session.query(DefaultAccount)] == [original]


def test_default_account_changes_work_with_access(client, test_company, mapping, company_account, auth_headers):
    default, account = mapping(test_company), company_account(test_company, 1910)

    responses = _default_account_requests(client, default, account, auth_headers)

    assert [r.status_code for r in responses] == [201, 200, 204]


# --- Monthly statistics ---


def test_monthly_statistics_access(client, test_company, other_company, auth_headers):
    def get(company, headers):
        params = {"company_id": company.id, "year": 2025}
        return client.get("/api/reports/monthly-statistics", params=params, headers=headers).status_code

    assert get(test_company, {}) == 401
    assert get(other_company, auth_headers) == 403
    assert get(test_company, auth_headers) == 200


# --- AI assistant ---


@pytest.fixture
def ai(db_session, tmp_path, monkeypatch):
    """AI enabled, files in a temporary directory and no real model. Returns the images the model was given."""
    db_session.add(AISettings(id=1, ai_enabled=True, ollama_url="http://ollama.invalid", ollama_model="test"))
    db_session.commit()
    monkeypatch.setattr(ai_assistant, "AI_UPLOADS_DIR", tmp_path / "ai")
    monkeypatch.setattr(ai_chat_service, "AI_UPLOADS_DIR", tmp_path / "ai")
    monkeypatch.setattr(attachment_service, "ATTACHMENTS_DIR", tmp_path / "attachments")
    (tmp_path / "ai").mkdir()
    # sse-starlette keeps one event for the whole process, tied to the first test's event loop
    monkeypatch.setattr(AppStatus, "should_exit_event", None)

    seen_images = []

    async def fake_generate(url, model, messages):
        seen_images.extend(messages[0]["images"])
        return ""

    async def fake_stream(url, model, messages, tools):
        yield {"message": {"content": "Hej"}}

    monkeypatch.setattr(ai_chat_service, "chat_generate", fake_generate)
    monkeypatch.setattr(ai_chat_service, "chat_stream", fake_stream)
    return seen_images


@pytest.fixture
def ai_upload(db_session, ai, tmp_path, admin_user):
    def make(company) -> AIUpload:
        name = f"{company.id}.png"
        (tmp_path / "ai" / name).write_bytes(b"receipt")
        upload = AIUpload(
            company_id=company.id,
            original_filename="kvitto.png",
            storage_filename=name,
            mime_type="image/png",
            size_bytes=7,
            created_by=admin_user.id,
        )
        db_session.add(upload)
        db_session.commit()
        return upload

    return make


def test_ai_upload_download_access(client, test_company, other_company, ai_upload, auth_headers):
    own, other = ai_upload(test_company), ai_upload(other_company)

    assert client.get(f"/api/ai/uploads/{own.id}").status_code == 401
    assert client.get(f"/api/ai/uploads/{other.id}", headers=auth_headers).status_code == 403
    response = client.get(f"/api/ai/uploads/{own.id}", headers=auth_headers)
    assert (response.status_code, response.content) == (200, b"receipt")


def test_ai_upload_to_attachment_access(client, db_session, test_company, other_company, ai_upload, auth_headers):
    own, other = ai_upload(test_company), ai_upload(other_company)

    assert client.post(f"/api/ai/uploads/{other.id}/to-attachment", headers=auth_headers).status_code == 403
    assert db_session.query(Attachment).count() == 0
    assert client.post(f"/api/ai/uploads/{own.id}/to-attachment", headers=auth_headers).status_code == 200


def test_ai_file_upload_access(client, tmp_path, test_company, other_company, ai, auth_headers):
    def upload(company):
        return client.post(
            "/api/ai/chat/upload",
            params={"company_id": company.id},
            files={"file": ("kvitto.png", b"\x89PNG", "image/png")},
            headers=auth_headers,
        ).status_code

    assert upload(other_company) == 403
    assert list((tmp_path / "ai").iterdir()) == []
    assert upload(test_company) == 200


def test_ai_chat_requires_company_access(client, db_session, other_company, ai, auth_headers):
    body = {"content": "Hej", "company_id": other_company.id}

    assert client.post("/api/ai/chat", json=body, headers=auth_headers).status_code == 403
    assert db_session.query(ChatSession).count() == 0


def test_ai_chat_only_reads_files_of_its_company(client, test_company, other_company, ai, ai_upload, auth_headers):
    own, other = ai_upload(test_company), ai_upload(other_company)

    def chat(upload):
        body = {"content": "Läs", "company_id": test_company.id, "attachment_ids": [upload.id]}
        response = client.post("/api/ai/chat", json=body, headers=auth_headers)
        assert response.status_code == 200
        assert "event: done" in response.text

    chat(other)
    assert ai == []
    chat(own)
    assert len(ai) == 1


def test_ai_chat_session_stays_in_its_company(
    client, db_session, test_user: User, test_company, other_company, ai, auth_headers
):
    session = ChatSession(user_id=test_user.id, company_id=other_company.id, title="Annat företag")
    db_session.add(session)
    db_session.commit()

    body = {"content": "Hej", "company_id": test_company.id, "session_id": session.id}
    response = client.post("/api/ai/chat", json=body, headers=auth_headers)

    assert "event: error" in response.text
    assert db_session.query(ChatMessage).count() == 0


# --- Logging ---


def test_token_and_email_are_not_printed(client, test_user, auth_headers, capsys):
    client.get("/api/auth/me", headers=auth_headers)
    client.get("/api/auth/me", headers={"Authorization": "Bearer secret-but-invalid-token"})

    output = "".join(capsys.readouterr())
    assert test_user.email not in output
    assert "secret-but" not in output
