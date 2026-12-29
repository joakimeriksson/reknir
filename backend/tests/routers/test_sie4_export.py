"""The exported SIE file, read back the way another bookkeeping program would read it."""

from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account, AccountType
from app.models.company import Company
from app.models.fiscal_year import FiscalYear
from app.models.user import CompanyUser
from app.models.verification import TransactionLine, Verification
from app.services.sie4_service import decode_sie, export_sie4, to_pc8


@pytest.fixture
def booked_year(db_session, test_company) -> FiscalYear:
    """A year with an opening balance that never changes, a sale, and an account that was switched off after use."""
    year = FiscalYear(
        company_id=test_company.id,
        year=2026,
        label="2026",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 12, 31),
        is_closed=False,
    )
    db_session.add(year)
    db_session.flush()
    accounts = {}
    for number, name, kind, opening, current, active in (
        (1220, "Inventarier och verktyg", AccountType.ASSET, "5000", "5000", True),
        (1930, "Företagskonto", AccountType.ASSET, "1000", "1250", True),
        (2081, "Aktiekapital", AccountType.EQUITY_LIABILITY, "-6000", "-6000", True),
        (2611, "Utgående moms", AccountType.EQUITY_LIABILITY, "0", "-50", True),
        (3011, "Försäljning tjänster – Sverige", AccountType.REVENUE, "0", "-200", False),
        (6570, "Bankkostnader", AccountType.COST_OTHER, "0", "0", True),
    ):
        accounts[number] = Account(
            company_id=test_company.id,
            fiscal_year_id=year.id,
            account_number=number,
            name=name,
            account_type=kind,
            opening_balance=Decimal(opening),
            current_balance=Decimal(current),
            active=active,
        )
    db_session.add_all(accounts.values())
    db_session.flush()
    verification = Verification(
        company_id=test_company.id,
        fiscal_year_id=year.id,
        series="A",
        verification_number=1,
        transaction_date=date(2026, 3, 1),
        description='Köp av "Åäö" – 10 €',
    )
    verification.transaction_lines = [
        TransactionLine(account_id=accounts[1930].id, debit=Decimal("250"), credit=Decimal("0")),
        TransactionLine(account_id=accounts[3011].id, debit=Decimal("0"), credit=Decimal("200")),
        TransactionLine(account_id=accounts[2611].id, debit=Decimal("0"), credit=Decimal("50")),
    ]
    db_session.add(verification)
    db_session.commit()
    return year


@pytest.fixture
def exported(client, auth_headers, test_company, booked_year) -> bytes:
    response = client.get(
        f"/api/sie4/export/{test_company.id}", params={"fiscal_year_id": booked_year.id}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    return response.content


def _balances(content: str, record: str) -> dict[str, Decimal]:
    rows = [line.split() for line in content.splitlines() if line.startswith(f"#{record} 0 ")]
    return {row[2]: Decimal(row[3]) for row in rows}


def test_file_is_in_the_character_set_it_declares(exported):
    content = exported.decode("cp437")
    assert "#FORMAT PC8" in content
    assert '#KONTO 1930 "Företagskonto"' in content
    assert '#KONTO 3011 "Försäljning tjänster - Sverige"' in content
    assert '#VER "A" 1 20260301 "Köp av \'Åäö\' - 10 EUR"' in content


def test_closing_balances_use_the_right_record(exported):
    content = exported.decode("cp437")
    # Balance sheet accounts, including the two that nothing was booked on
    assert _balances(content, "UB") == {"1220": 5000, "1930": 1250, "2081": -6000, "2611": -50}
    # Income statement accounts
    assert _balances(content, "RES") == {"3011": -200}
    assert sum(_balances(content, "UB").values()) + sum(_balances(content, "RES").values()) == 0


def test_every_booked_account_is_listed_even_if_inactive(exported):
    lines = [line.split() for line in exported.decode("cp437").splitlines()]
    listed = {row[1] for row in lines if row and row[0] == "#KONTO"}
    booked = {row[1] for row in lines if row and row[0] == "#TRANS"}
    assert "3011" in booked and booked <= listed


@pytest.mark.parametrize("encoding", ["cp437", "utf-8"])
def test_file_can_be_imported_again(client, auth_headers, db_session, test_user, exported, encoding):
    """UTF-8 is what Reknir wrote before, so those files must still be readable."""
    other = Company(
        name="Kopia AB",
        org_number="556000-0001",
        fiscal_year_start=date(2026, 1, 1),
        fiscal_year_end=date(2026, 12, 31),
    )
    db_session.add(other)
    db_session.flush()
    db_session.add(CompanyUser(user_id=test_user.id, company_id=other.id))
    db_session.commit()

    response = client.post(
        f"/api/sie4/import/{other.id}",
        files={"file": ("export.se", exported.decode("cp437").encode(encoding))},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["verifications_created"] == 1 and response.json()["errors"] == []

    accounts = {a.account_number: a for a in db_session.query(Account).filter(Account.company_id == other.id)}
    assert accounts[1930].name == "Företagskonto"
    assert {n: a.current_balance for n, a in accounts.items() if a.current_balance} == {
        1220: 5000,
        1930: 1250,
        2081: -6000,
        2611: -50,
        3011: -200,
    }
    # Nothing is lost on the way: the copy exports the same accounts, balances and entries
    ignored = ("#FNAMN", "#ORGNR", "#GEN")
    copy = export_sie4(db_session, other.id, response.json()["fiscal_year_id"])
    original = decode_sie(exported)
    assert [x for x in copy.splitlines() if not x.startswith(ignored)] == [
        x for x in original.splitlines() if not x.startswith(ignored)
    ]


def test_characters_outside_the_character_set_are_replaced():
    assert to_pc8("Åsa Öberg, 5 × 20 m² “rea” 日") == "Åsa Öberg, 5 ? 20 m² 'rea' ?"
    assert to_pc8("A\u030a a\u0308 š") == "Å ä s"
