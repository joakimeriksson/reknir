"""Documents saved on a fiscal year (/api/fiscal-years/{id}/documents)."""

import pytest

from app.models.attachment import Attachment, AttachmentLink
from app.models.compliance import AuditLog
from app.models.fiscal_year import FiscalYear
from app.services import attachment_service


@pytest.fixture(autouse=True)
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(attachment_service, "ATTACHMENTS_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def year(test_company_with_fiscal_year) -> FiscalYear:
    return test_company_with_fiscal_year[1]


def upload(client, headers, year_id, kind="annual_report", name="årsredovisning.pdf", content=b"%PDF-1.4 a"):
    return client.post(
        f"/api/fiscal-years/{year_id}/documents",
        data={"kind": kind},
        files={"file": (name, content, "application/pdf")},
        headers=headers,
    )


def close(db_session, year):
    year.is_closed = True
    db_session.commit()


def test_documents_can_be_added_to_a_closed_year(client, auth_headers, db_session, year):
    close(db_session, year)
    r = upload(client, auth_headers, year.id)
    assert r.status_code == 201, r.text
    assert r.json()["role"] == "annual_report"
    assert upload(client, auth_headers, year.id, "tax_return", "ink2.pdf", b"%PDF-1.4 b").status_code == 201

    listed = client.get(f"/api/fiscal-years/{year.id}/documents", headers=auth_headers).json()
    assert [(d["role"], d["original_filename"]) for d in listed] == [
        ("annual_report", "årsredovisning.pdf"),
        ("tax_return", "ink2.pdf"),
    ]
    content = client.get(f"/api/attachments/{listed[0]['attachment_id']}/content", headers=auth_headers)
    assert content.content == b"%PDF-1.4 a"
    summaries = [a.summary for a in db_session.query(AuditLog).filter(AuditLog.table_name == "attachment_links")]
    assert f"Dokument tillagt för {year.label}: Årsredovisning (årsredovisning.pdf)" in summaries


def test_same_file_twice_is_refused_and_leaves_no_stray_file(client, auth_headers, db_session, year, storage):
    assert upload(client, auth_headers, year.id).status_code == 201
    assert upload(client, auth_headers, year.id, name="kopia.pdf").status_code == 409
    assert db_session.query(Attachment).count() == 1
    assert len(list(storage.iterdir())) == 1


@pytest.mark.parametrize("kind", ["archived_pdf", "receipt"])
def test_only_document_kinds_are_accepted(client, auth_headers, year, storage, kind):
    assert upload(client, auth_headers, year.id, kind).status_code == 400
    assert list(storage.iterdir()) == []


def test_other_file_types_are_refused(client, auth_headers, year):
    r = client.post(
        f"/api/fiscal-years/{year.id}/documents",
        data={"kind": "annual_report"},
        files={"file": ("rapport.html", b"<script>", "text/html")},
        headers=auth_headers,
    )
    assert r.status_code == 400


def test_only_an_admin_removes_from_a_closed_year(client, auth_headers, admin_auth_headers, db_session, year, storage):
    attachment_id = upload(client, auth_headers, year.id).json()["attachment_id"]
    close(db_session, year)
    url = f"/api/fiscal-years/{year.id}/documents/{attachment_id}"
    assert client.delete(url, headers=auth_headers).status_code == 403
    assert client.delete(f"/api/attachments/{attachment_id}", headers=admin_auth_headers).status_code == 403

    assert client.delete(url, headers=admin_auth_headers).status_code == 204
    assert client.get(f"/api/fiscal-years/{year.id}/documents", headers=auth_headers).json() == []
    # the file is kept as an unlinked attachment, and the removal is in the history
    assert db_session.query(Attachment).count() == 1 and len(list(storage.iterdir())) == 1
    assert db_session.query(AuditLog).filter(AuditLog.summary.like("Dokument borttaget från%")).count() == 1
    assert client.delete(url, headers=admin_auth_headers).status_code == 404


def test_user_removes_from_an_open_year(client, auth_headers, db_session, year):
    attachment_id = upload(client, auth_headers, year.id).json()["attachment_id"]
    url = f"/api/fiscal-years/{year.id}/documents/{attachment_id}"
    assert client.delete(url, headers=auth_headers).status_code == 204
    assert db_session.query(AttachmentLink).count() == 0


def test_a_year_with_documents_is_not_deleted(client, auth_headers, db_session, year):
    attachment_id = upload(client, auth_headers, year.id).json()["attachment_id"]
    r = client.delete(f"/api/fiscal-years/{year.id}", headers=auth_headers)
    assert r.status_code == 400 and "dokument" in r.json()["detail"]
    client.delete(f"/api/fiscal-years/{year.id}/documents/{attachment_id}", headers=auth_headers)
    assert client.delete(f"/api/fiscal-years/{year.id}", headers=auth_headers).status_code == 204


def test_another_company_is_refused(client, auth_headers, factory):
    other = factory.create_company(name="Annat AB", org_number="556677-8899")
    year_id = factory.create_fiscal_year(other).id
    assert client.get(f"/api/fiscal-years/{year_id}/documents", headers=auth_headers).status_code == 403
    assert upload(client, auth_headers, year_id).status_code == 403
    assert client.delete(f"/api/fiscal-years/{year_id}/documents/1", headers=auth_headers).status_code == 403


def test_unknown_year_is_not_found(client, auth_headers):
    assert client.get("/api/fiscal-years/9999/documents", headers=auth_headers).status_code == 404
