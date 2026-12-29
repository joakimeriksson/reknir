"""Tests for the account commands, which are the way back in when no admin can log in."""

import sys

import pytest

from app import cli
from app.services.auth_service import verify_password
from tests.conftest import TestingSessionLocal


@pytest.fixture
def run_cli(monkeypatch, db_session):
    """Run ``python -m app.cli <args>`` against the test database."""
    monkeypatch.setattr(cli, "SessionLocal", TestingSessionLocal)
    monkeypatch.setenv("APP_URL", "https://reknir.example.com/")

    def run(*args: str) -> None:
        monkeypatch.setattr(sys, "argv", ["app.cli", *args])
        try:
            cli.main()
        except SystemExit as e:
            assert not e.code, f"exit code {e.code}"

    return run


def test_list_users(run_cli, capsys, test_user):
    run_cli("list-users")
    assert test_user.email in capsys.readouterr().out


def test_reset_link_lets_the_user_choose_a_new_password(run_cli, capsys, client, test_user):
    run_cli("reset-link", test_user.email)
    prefix = "https://reknir.example.com/reset-password/"
    link = next(word for word in capsys.readouterr().out.split() if word.startswith(prefix))

    r = client.post(f"/api/auth/password-reset/{link.removeprefix(prefix)}", json={"password": "newpassword123"})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/login", data={"username": test_user.email, "password": "newpassword123"})
    assert r.status_code == 200, r.text


def test_reset_password_prints_the_new_password(run_cli, capsys, db_session, test_user):
    run_cli("reset-password", test_user.email)
    new_password = capsys.readouterr().out.split()[-1]
    db_session.refresh(test_user)
    assert verify_password(new_password, test_user.hashed_password)
