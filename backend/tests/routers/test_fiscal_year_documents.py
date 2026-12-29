"""Documents saved on a fiscal year (/api/fiscal-years/{id}/documents)."""

from datetime import date

import pytest

from app.models.account import Account, AccountType
from app.models.attachment import Attachment, AttachmentLink
from app.models.compliance import AuditLog
from app.models.fiscal_year import FiscalYear
from app.models.verification import Verification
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
    summaries = [a.summary for a in db_session.query(AuditLog).filter(AuditLog.record_id == year.id)]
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


@pytest.mark.parametrize("content", [b"", b"PK\x03\x04 a Word file"])
def test_a_file_that_cannot_be_read_is_refused(client, auth_headers, db_session, year, storage, content):
    assert upload(client, auth_headers, year.id, content=content).status_code == 400
    assert db_session.query(Attachment).count() == 0 and list(storage.iterdir()) == []


def test_the_content_decides_the_type(client, auth_headers, year):
    r = upload(client, auth_headers, year.id, name="skannad.pdf", content=b"\x89PNG\r\n\x1a\n")
    assert r.status_code == 201 and r.json()["mime_type"] == "image/png"


def test_nothing_is_left_when_the_file_cannot_be_written(client, auth_headers, db_session, year, storage, monkeypatch):
    async def disk_full(file, storage_filename):
        (storage / storage_filename).write_bytes(b"%PDF")
        raise OSError("No space left on device")

    monkeypatch.setattr(attachment_service, "save_file", disk_full)
    with pytest.raises(OSError):
        upload(client, auth_headers, year.id)
    assert db_session.query(Attachment).count() == 0 and list(storage.iterdir()) == []


def test_a_year_deleted_during_the_upload_gets_no_document(
    client, auth_headers, db_session, year, storage, monkeypatch
):
    save_file = attachment_service.save_file

    async def save_and_delete_year(file, storage_filename):
        saved = await save_file(file, storage_filename)
        db_session.query(FiscalYear).filter(FiscalYear.id == year_id).delete(synchronize_session=False)
        db_session.commit()
        return saved

    year_id = year.id
    monkeypatch.setattr(attachment_service, "save_file", save_and_delete_year)
    assert upload(client, auth_headers, year_id).status_code == 404
    assert db_session.query(AttachmentLink).count() == 0 and list(storage.iterdir()) == []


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


def test_a_year_with_verifications_is_not_deleted(client, auth_headers, db_session, year):
    upload(client, auth_headers, year.id)
    db_session.add(
        Verification(
            company_id=year.company_id,
            fiscal_year_id=year.id,
            series="A",
            verification_number=1,
            transaction_date=date(2025, 1, 2),
            registration_date=date(2025, 1, 2),
            description="Test",
        )
    )
    db_session.commit()
    r = client.delete(f"/api/fiscal-years/{year.id}", headers=auth_headers)
    # not the documents: taking them off would be for nothing
    assert r.status_code == 400 and "verifikationer" in r.json()["detail"]


def test_an_unused_year_is_deleted_with_its_accounts(client, auth_headers, db_session, year):
    db_session.add(
        Account(
            company_id=year.company_id,
            fiscal_year_id=year.id,
            account_number=1930,
            name="Bank",
            account_type=AccountType.ASSET,
        )
    )
    db_session.commit()
    assert client.delete(f"/api/fiscal-years/{year.id}", headers=auth_headers).status_code == 204
    assert db_session.query(Account).count() == 0


def test_deleting_the_file_is_in_the_history(client, auth_headers, db_session, year):
    attachment_id = upload(client, auth_headers, year.id).json()["attachment_id"]
    client.delete(f"/api/fiscal-years/{year.id}/documents/{attachment_id}", headers=auth_headers)
    assert client.delete(f"/api/attachments/{attachment_id}", headers=auth_headers).status_code == 204
    entry = db_session.query(AuditLog).filter(AuditLog.table_name == "attachments").one()
    assert entry.summary == "Bilaga raderad: årsredovisning.pdf" and entry.user_email == "testuser@example.com"


def test_another_company_is_refused(client, auth_headers, factory):
    other = factory.create_company(name="Annat AB", org_number="556677-8899")
    year_id = factory.create_fiscal_year(other).id
    assert client.get(f"/api/fiscal-years/{year_id}/documents", headers=auth_headers).status_code == 403
    assert upload(client, auth_headers, year_id).status_code == 403
    assert client.delete(f"/api/fiscal-years/{year_id}/documents/1", headers=auth_headers).status_code == 403


def test_unknown_year_is_not_found(client, auth_headers):
    assert client.get("/api/fiscal-years/9999/documents", headers=auth_headers).status_code == 404
