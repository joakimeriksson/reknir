"""Accounts that matter for the tax return, found by number and name.

A cost that is not deductible is added back to the result, and income that is
not taxable is taken out (INK2S 4.3c / 4.5c, NE R13 / R14). BAS has accounts for
them. The name decides first ("ej avdragsgill", "skattefri"). The number alone
is not enough, since a company's chart may use it for something else (Reknir's
own chart has traktamente on 6072), so a BAS number counts when the name fits.

``unsupported`` lists what Reknir does not handle in the tax return, so the
closing can say so instead of leaving it out in silence.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.models.account import Account

ZERO = Decimal("0")

# BAS number -> words of which one must be in the account's name
NON_DEDUCTIBLE_ACCOUNTS: dict[int, tuple[str, ...]] = {
    5982: ("spons",),
    6072: ("representation",),
    6342: ("skadestånd",),
    6392: ("riskkostnad",),
    6982: ("förening", "medlem"),
    6992: ("övriga externa",),
    7622: ("hälsovård", "sjukvård"),
    7623: ("sjukvård",),
    7632: ("representation",),
    # "Det finns vissa ränteutgifter som inte är avdragsgilla alls, till exempel
    # utgiftsränta på skattekontot" (Skatteverket)
    8423: ("skatt", "avgift"),
}
_NOT_DEDUCTIBLE = ("ej avdragsgill", "inte avdragsgill", "icke avdragsgill")


def is_non_deductible(number: int, name: str | None) -> bool:
    lowered = (name or "").lower()
    if not 4000 <= number <= 8989:
        return False
    if any(hint in lowered for hint in _NOT_DEDUCTIBLE):
        return True
    if "avdragsgill" in lowered:  # "Representation, avdragsgill"
        return False
    if 8400 <= number <= 8499 and "skattekonto" in lowered:
        return True
    return any(word in lowered for word in NON_DEDUCTIBLE_ACCOUNTS.get(number, ()))


def is_tax_free(number: int, name: str | None) -> bool:
    lowered = (name or "").lower()
    if not (3000 <= number <= 3999 or 8000 <= number <= 8399):
        return False
    if "skattefri" in lowered or "ej skattepliktig" in lowered:
        return True
    return 8300 <= number <= 8399 and "skattekonto" in lowered  # interest on the tax account


def _rows(
    accounts: dict[int, Account], balances: dict[int, Decimal], excluded: set[int], test, sign: int
) -> list[dict]:
    rows = []
    for number, account in sorted(accounts.items()):
        amount = balances.get(number, ZERO) * sign
        if amount and test(number, account.name):
            rows.append(
                {"account_number": number, "name": account.name, "amount": amount, "included": number not in excluded}
            )
    return rows


def non_deductible_accounts(
    accounts: dict[int, Account], balances: dict[int, Decimal], excluded: set[int] = frozenset()
) -> list[dict]:
    return _rows(accounts, balances, excluded, is_non_deductible, 1)


def tax_free_accounts(
    accounts: dict[int, Account], balances: dict[int, Decimal], excluded: set[int] = frozenset()
) -> list[dict]:
    return _rows(accounts, balances, excluded, is_tax_free, -1)


def included_sum(rows: list[dict]) -> Decimal:
    return sum((row["amount"] for row in rows if row["included"]), ZERO)


# ---------------------------------------------------------------------------
# what Reknir does not handle
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Unsupported:
    code: str
    title: str
    detail: str
    ranges: tuple[tuple[int, int], ...]
    forms: tuple[str, ...]  # CompanyFormProfile.tax_return


UNSUPPORTED: tuple[Unsupported, ...] = (
    Unsupported(
        "property",
        "Byggnader eller mark i bokföringen",
        "Reknir räknar inte ut skattemässig avskrivning på byggnader och markanläggningar, och inte heller "
        "fastighetsskatt eller fastighetsavgift. Kontrollera det i deklarationen hos Skatteverket.",
        ((1110, 1179),),
        ("INK2", "NE"),
    ),
    Unsupported(
        "shares_sold",
        "Aktier eller andelar har sålts",
        "Vinst och förlust på aktier och andelar beskattas ofta på ett annat sätt än den bokförs. Reknir räknar inte på "
        "det. Fyll i punkterna 4.7 och 4.8 i INK2S hos Skatteverket.",
        ((8020, 8029), (8120, 8129), (8220, 8229), (8350, 8359)),
        ("INK2",),
    ),
    Unsupported(
        "dividends",
        "Utdelning från aktier eller andelar",
        "Utdelning på onoterade aktier som bolaget äger är oftast skattefri, men Reknir kan inte avgöra det. Är den "
        "skattefri lägger du till beloppet under intäkter som inte är skattepliktiga i steg 3.",
        ((8010, 8019), (8110, 8119), (8210, 8219)),
        ("INK2",),
    ),
    Unsupported(
        "financial_write_downs",
        "Nedskrivning av aktier eller andra placeringar",
        "En sådan nedskrivning är oftast inte avdragsgill, och en återförd nedskrivning oftast inte skattepliktig. Lägg "
        "till beloppet i steg 3 om det gäller bolaget.",
        ((8070, 8089), (8170, 8189), (8270, 8289), (8370, 8389)),
        ("INK2",),
    ),
    Unsupported(
        "partnership",
        "Andel i handelsbolag",
        "Bolaget ska lämna bilagan N3B, som Reknir inte gör. Fyll i den hos Skatteverket.",
        ((1357, 1357), (8030, 8039), (8130, 8139), (8240, 8249)),
        ("INK2",),
    ),
    Unsupported(
        "pension_provision",
        "Avsättning för pensioner",
        "Reknir räknar inte ut avkastningsskatt på pensionsavsättningar, och tar inte med dem i underlaget för särskild "
        "löneskatt. Kontrollera punkterna 1.4 och 1.6 i Inkomstdeklaration 2.",
        ((2210, 2219), (2230, 2239)),
        ("INK2",),
    ),
    Unsupported(
        "replacement_reserve",
        "Ersättningsfond i bokföringen",
        "Företaget ska lämna en särskild bilaga för ersättningsfonder, som Reknir inte gör. Fyll i den hos Skatteverket.",
        ((2160, 2169),),
        ("INK2", "NE"),
    ),
)


def unsupported(tax_return: str, opening: dict[int, Decimal], balances: dict[int, Decimal]) -> list[dict]:
    """The items above that the books show, with the accounts that show them."""
    found = []
    for item in UNSUPPORTED:
        if tax_return not in item.forms:
            continue
        numbers = sorted(
            n
            for n in set(opening) | set(balances)
            if any(first <= n <= last for first, last in item.ranges)
            and (balances.get(n) or (n < 3000 and opening.get(n)))
        )
        if numbers:
            found.append({"code": item.code, "title": item.title, "detail": item.detail, "accounts": numbers})
    return found
