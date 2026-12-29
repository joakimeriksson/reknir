"""Numbers and balances when somebody else books at the same time.

SQLite has no row locks, so what is tested here is what happens around them.
"""

import inspect
from datetime import date
from decimal import Decimal

import pytest

from app.database import get_db
from app.models.account import Account, AccountType
from app.models.fiscal_year import FiscalYear
from app.services import ledger_service
from app.services.ledger_service import PostingLine
from tests.conftest import TestingSessionLocal


@pytest.fixture
def book(db_session, factory):
    company = factory.create_company()
    company_id, year_id = company.id, factory.create_fiscal_year(company).id
    for number in (1930, 6110):
        account = {"account_number": number, "name": str(number), "account_type": AccountType.ASSET}
        db_session.add(Account(company_id=company_id, fiscal_year_id=year_id, **account))
    db_session.commit()

    def post(db, amount):
        lines = [PostingLine(6110, Decimal(amount)), PostingLine(1930, credit=Decimal(amount))]
        return ledger_service.post_verification(
            db,
            company_id=company_id,
            fiscal_year=db.get(FiscalYear, year_id),
            series="A",
            transaction_date=date(2025, 6, 2),
            description="Papper",
            lines=lines,
        )

    return post


def balance(db, number=1930):
    return db.query(Account).filter(Account.account_number == number).one().current_balance


def test_what_somebody_else_has_just_booked_is_not_overwritten(db_session, book):
    with TestingSessionLocal() as mine, TestingSessionLocal() as theirs:
        kept = mine.query(Account).all()  # read before the others are done
        assert [a.current_balance for a in kept] == [0, 0]
        assert book(theirs, 100).verification_number == 1
        theirs.commit()
        assert book(mine, 50).verification_number == 2
        mine.commit()
    db_session.expire_all()
    assert (balance(db_session), balance(db_session, 6110)) == (-150, 150)


def test_a_balance_changed_in_the_same_transaction_is_kept(db_session, book):
    account = db_session.query(Account).filter(Account.account_number == 1930).one()
    account.current_balance = Decimal(1000)  # not saved yet
    book(db_session, 100)
    book(db_session, 100)
    db_session.commit()
    assert balance(db_session) == 800


def test_the_session_is_closed_without_letting_another_request_in_between():
    """Otherwise a request that waits for a lock stops the one that is to release it, and Reknir hangs."""
    assert inspect.isasyncgenfunction(get_db)
