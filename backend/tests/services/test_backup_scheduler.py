"""The scheduled backup, when several server processes each run the scheduler."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from app.models.backup_schedule import BackupSchedule
from app.services import backup_scheduler, backup_service

DUE = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)
LATER = DUE + timedelta(days=1)


@pytest.fixture
def schedule(db_session, monkeypatch):
    db_session.add(BackupSchedule(id=1, enabled=True, interval_hours=24, max_backups=3, next_backup_at=DUE))
    db_session.commit()
    monkeypatch.setattr(backup_scheduler, "SessionLocal", sessionmaker(bind=db_session.get_bind()))

    def read() -> BackupSchedule:
        db_session.expire_all()
        return db_session.get(BackupSchedule, 1)

    return read


def test_only_one_process_takes_the_backup_that_is_due(schedule):
    assert [backup_scheduler._claim_backup(DUE, LATER) for _ in range(4)] == [True, False, False, False]
    assert schedule().next_backup_at.replace(tzinfo=UTC) == LATER


def test_the_first_backup_ever_is_taken_once(schedule, db_session):
    schedule().next_backup_at = None
    db_session.commit()
    assert [backup_scheduler._claim_backup(None, LATER) for _ in range(2)] == [True, False]


def test_a_process_that_has_not_heard_of_a_change_leaves_the_backup_alone(schedule, db_session):
    schedule().enabled = False
    db_session.commit()
    assert not backup_scheduler._claim_backup(DUE, LATER)


def test_a_failed_backup_is_not_noted_as_done(schedule, monkeypatch):
    def fail():
        raise RuntimeError("disken är full")

    monkeypatch.setattr(backup_service, "create_backup", fail)
    backup_scheduler._run_backup(3)
    assert schedule().last_backup_at is None

    monkeypatch.setattr(backup_service, "create_backup", lambda: None)
    monkeypatch.setattr(backup_service, "enforce_retention", lambda max_backups: None)
    backup_scheduler._run_backup(3)
    assert schedule().last_backup_at is not None


def test_backups_started_in_the_same_second_do_not_share_a_file(tmp_path, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return DUE

    (tmp_path / "uploads" / "attachments").mkdir(parents=True)
    (tmp_path / "uploads" / "attachments" / "receipt.pdf").write_bytes(bytes(range(256)) * 20_000)
    monkeypatch.setattr(backup_service, "datetime", Clock)
    monkeypatch.setattr(backup_service, "UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(backup_service, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(backup_service, "_pg_dump", lambda path: path.write_bytes(b"PGDMP fake dump"))
    monkeypatch.setattr(backup_service, "get_applied_schema_version", lambda: "039")

    with ThreadPoolExecutor(4) as pool:
        archives = list(pool.map(lambda _: backup_service.create_backup(), range(4)))

    for archive in archives:
        backup_service.verify_sql_backup(archive)
    assert [p.name for p in (tmp_path / "backups").iterdir()] == [archives[0].name]
