"""Accounts per fiscal year: find one by number, or create it from BAS when it is missing.

The BAS chart seeded into a new company has only the most used accounts. The
year-end closing needs others (2099, 8999, 8910, 2512, 21xx, 17xx, 29xx ...),
so they are created on demand, with their BAS name and an account type derived
from the number.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.models.account import Account, AccountType

# BAS 2024 names of accounts that may be created when something is booked on them,
# besides those of the chart that a new company starts with.
BAS_ACCOUNT_NAMES: dict[int, str] = {
    1019: "Ackumulerade avskrivningar på balanserade utgifter",
    1029: "Ackumulerade avskrivningar på koncessioner m.m.",
    1039: "Ackumulerade avskrivningar på patent",
    1049: "Ackumulerade avskrivningar på licenser",
    1059: "Ackumulerade avskrivningar på varumärken",
    1069: "Ackumulerade avskrivningar på hyresrätter",
    1079: "Ackumulerade avskrivningar på goodwill",
    1099: "Ackumulerade avskrivningar på övriga immateriella anläggningstillgångar",
    1129: "Ackumulerade avskrivningar på förbättringsutgifter på annans fastighet",
    1210: "Maskiner och andra tekniska anläggningar",
    1219: "Ackumulerade avskrivningar på maskiner och andra tekniska anläggningar",
    1220: "Inventarier och verktyg",
    1228: "Ackumulerade nedskrivningar på inventarier och verktyg",
    1229: "Ackumulerade avskrivningar på inventarier och verktyg",
    1240: "Bilar och andra transportmedel",
    1249: "Ackumulerade avskrivningar på bilar och andra transportmedel",
    1250: "Datorer",
    1259: "Ackumulerade avskrivningar på datorer",
    1410: "Lager av råvaror",
    1420: "Lager av tillsatsmaterial och förnödenheter",
    1440: "Produkter i arbete",
    1450: "Lager av färdiga varor",
    1460: "Lager av handelsvaror",
    1510: "Kundfordringar",
    1630: "Avräkning för skatter och avgifter (skattekonto)",
    1680: "Andra kortfristiga fordringar",
    1710: "Förutbetalda hyreskostnader",
    1720: "Förutbetalda leasingavgifter",
    1730: "Förutbetalda försäkringspremier",
    1750: "Upplupna hyresintäkter",
    1790: "Övriga förutbetalda kostnader och upplupna intäkter",
    2010: "Eget kapital",
    2011: "Egna varuuttag",
    2012: "Avräkning för skatter och avgifter",
    2013: "Övriga egna uttag",
    2017: "Årets kapitaltillskott",
    2018: "Övriga egna insättningar",
    2019: "Årets resultat",
    2081: "Aktiekapital",
    2091: "Balanserad vinst eller förlust",
    2098: "Vinst eller förlust från föregående år",
    2099: "Årets resultat",
    2420: "Förskott från kunder",
    2440: "Leverantörsskulder",
    2512: "Beräknad inkomstskatt",
    2514: "Beräknad särskild löneskatt på pensionskostnader",
    2624: "Utgående moms omvänd betalningsskyldighet, 12%",
    2634: "Utgående moms omvänd betalningsskyldighet, 6%",
    2893: "Skulder till närstående personer, kortfristig del",
    2898: "Outtagen vinstutdelning",
    2920: "Upplupna semesterlöner",
    2940: "Upplupna lagstadgade sociala och andra avgifter",
    2960: "Upplupna räntekostnader",
    2970: "Förutbetalda intäkter",
    2990: "Övriga upplupna kostnader och förutbetalda intäkter",
    3004: "Försäljning inom Sverige, momsfri",
    3973: "Vinst vid avyttring av maskiner och inventarier",
    4516: "Inköp av varor från annat EU-land, 12%",
    4517: "Inköp av varor från annat EU-land, 6%",
    4536: "Inköp av tjänster från annat EU-land, 12%",
    4537: "Inköp av tjänster från annat EU-land, 6%",
    4598: "Motkonto beräknad omvänd moms",
    4910: "Förändring av lager av råvaror",
    4920: "Förändring av lager av tillsatsmaterial och förnödenheter",
    4940: "Förändring av produkter i arbete",
    4950: "Förändring av lager av färdiga varor",
    4960: "Förändring av lager av handelsvaror",
    7090: "Förändring av semesterlöneskuld",
    7510: "Arbetsgivaravgifter",
    7519: "Arbetsgivaravgifter för semester- och löneskulder",
    7533: "Särskild löneskatt för pensionskostnader",
    7730: "Nedskrivningar av maskiner och inventarier",
    7810: "Avskrivningar på immateriella anläggningstillgångar",
    7831: "Avskrivningar på maskiner och andra tekniska anläggningar",
    7832: "Avskrivningar på inventarier och verktyg",
    7834: "Avskrivningar på bilar och andra transportmedel",
    7835: "Avskrivningar på datorer",
    7840: "Avskrivningar på förbättringsutgifter på annans fastighet",
    7973: "Förlust vid avyttring av maskiner och inventarier",
    8811: "Avsättning till periodiseringsfond",
    8819: "Återföring från periodiseringsfond",
    8910: "Skatt som belastar årets resultat",
    8999: "Årets resultat",
}

# Periodiseringsfonder: one account per tax year, 2120 + the year's last digit
# (2125 = Periodiseringsfond 2025). A fund lives at most six years, so the digit
# is unique among the funds a company can have at the same time.
PERIODISERINGSFOND_BASE = 2120


def periodiseringsfond_account(tax_year: int) -> int:
    return PERIODISERINGSFOND_BASE + tax_year % 10


def is_periodiseringsfond_account(account_number: int) -> bool:
    return 2120 <= account_number <= 2129


def account_type_for_number(account_number: int) -> AccountType:
    """BAS account class from the number. 80xx-83xx are financial income."""
    if account_number < 2000:
        return AccountType.ASSET
    if account_number < 3000:
        return AccountType.EQUITY_LIABILITY
    if account_number < 4000:
        return AccountType.REVENUE
    if account_number < 5000:
        return AccountType.COST_GOODS
    if account_number < 6000:
        return AccountType.COST_LOCAL
    if account_number < 7000:
        return AccountType.COST_OTHER
    if account_number < 8000:
        return AccountType.COST_PERSONNEL
    if account_number < 8400:
        return AccountType.REVENUE
    return AccountType.COST_MISC


@lru_cache
def _starting_chart() -> dict[int, str]:
    file = Path(__file__).parent.parent / "data" / "bas_2024.json"
    return {a["account_number"]: a["name"] for a in json.loads(file.read_text(encoding="utf-8"))["accounts"]}


def bas_name(account_number: int) -> str | None:
    """The BAS name, for the accounts Reknir knows about."""
    if is_periodiseringsfond_account(account_number):
        return "Periodiseringsfond"
    return BAS_ACCOUNT_NAMES.get(account_number) or _starting_chart().get(account_number)


def default_name(account_number: int) -> str:
    return bas_name(account_number) or f"Konto {account_number}"


def find_account(db: Session, company_id: int, fiscal_year_id: int, account_number: int) -> Account | None:
    return (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.fiscal_year_id == fiscal_year_id,
            Account.account_number == account_number,
        )
        .first()
    )


def ensure_account(
    db: Session, company_id: int, fiscal_year_id: int, account_number: int, name: str | None = None
) -> Account:
    """The account with this number in the fiscal year; created (active, zero balance) if missing.

    An inactive account is re-activated: something is about to be posted on it.
    """
    account = find_account(db, company_id, fiscal_year_id, account_number)
    if account is not None:
        if not account.active:
            account.active = True
        return account
    account = Account(
        company_id=company_id,
        fiscal_year_id=fiscal_year_id,
        account_number=account_number,
        name=name or default_name(account_number),
        account_type=account_type_for_number(account_number),
        opening_balance=0,
        current_balance=0,
        active=True,
        is_bas_account=account_number in BAS_ACCOUNT_NAMES or is_periodiseringsfond_account(account_number),
    )
    db.add(account)
    db.flush()
    return account
