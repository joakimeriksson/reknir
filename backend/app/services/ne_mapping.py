"""From BAS accounts to the rows of the NE appendix (enskild firma).

The income statement rows (R1-R10) and most balance rows follow BAS's
kopplingstabell for NE ("NE_EJ_K1", accounts in BAS 2023). BAS lists 30xx-37xx
and 39xx on both R1 and R2, since it depends on what the firm books there; here
the account's name and the firm's VAT registration decide.

The balance rows depend on the kind of annual accounts. With a förenklat
årsbokslut the debts for VAT, employer contributions and the employees' tax are
"Skatteskulder" (B14), and a VAT claim is not set off against the other debts
but goes to B8 (Skatteverket, SKV 282 edition 9, p. 36-37). With an ordinary
årsbokslut BAS puts them on B16 and nothing on B14.

Every row is in whole kronor with the öre dropped, and the sums are the form's
own: R11 = R1..R4 - R5..R10 and B10 = assets - debts.
"""

from __future__ import annotations

from decimal import ROUND_DOWN, Decimal

ZERO = Decimal("0")

ASSET_ROWS = ("B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9")
DEBT_ROWS = ("B11", "B12", "B13", "B14", "B15", "B16")
INCOME_ROWS = ("R1", "R2", "R3", "R4")
COST_ROWS = ("R5", "R6", "R7", "R8", "R9", "R10")

_BALANCE: list[tuple[int, int, str]] = [
    (1000, 1099, "B1"),
    (1100, 1129, "B2"),
    (1130, 1149, "B3"),
    (1150, 1179, "B2"),
    (1180, 1189, "B3"),
    (1190, 1199, "B2"),
    (1200, 1290, "B4"),
    (1291, 1291, "B3"),
    (1292, 1299, "B4"),
    (1300, 1399, "B5"),
    (1400, 1499, "B6"),
    (1500, 1599, "B7"),
    (1600, 1899, "B8"),
    (1900, 1999, "B9"),
    # 20xx is equity (B10, computed). 25xx is the owner's own tax, which is no
    # debt of the firm, so it stays inside B10 too.
    (2100, 2199, "B11"),
    (2200, 2299, "B12"),
    (2300, 2399, "B13"),
    (2400, 2409, "B16"),
    (2410, 2419, "B13"),
    (2420, 2439, "B16"),
    (2440, 2449, "B15"),
    (2450, 2459, "B16"),
    (2460, 2479, "B15"),
    (2480, 2489, "B13"),
    (2490, 2499, "B16"),
    (2600, 2999, "B16"),
]

# Taxes reported in the firm's own returns. Each group is one debt or one claim.
_VAT = ((2610, 2659),)
_EMPLOYER = ((2710, 2719), (2730, 2731))
_OTHER_TAX = ((2660, 2699),)  # excise duties, VAT in other EU countries: per account

# "±" = income (R4) when the account has a credit balance, cost (R8) when debit
_RESULT: list[tuple[int, int, str]] = [
    (3800, 3899, "R4"),
    (4000, 4999, "R5"),
    (5000, 6999, "R6"),
    (7000, 7699, "R7"),
    (7700, 7719, "R10"),
    (7720, 7729, "R9"),
    (7730, 7739, "R10"),
    (7740, 7749, "R8"),
    (7750, 7769, "R10"),
    (7770, 7779, "R9"),
    (7780, 7789, "R10"),
    (7790, 7799, "R8"),
    (7800, 7819, "R10"),
    (7820, 7829, "R9"),
    (7830, 7839, "R10"),
    (7840, 7849, "R9"),
    (7850, 7899, "R10"),
    (7900, 7999, "R8"),
    (8000, 8009, "±"),
    (8010, 8019, "R4"),
    (8020, 8069, "±"),
    (8070, 8089, "R8"),
    (8090, 8109, "±"),
    (8110, 8119, "R4"),
    (8120, 8169, "±"),
    (8170, 8189, "R8"),
    (8190, 8199, "±"),
    (8200, 8219, "R4"),
    (8220, 8249, "±"),
    (8250, 8269, "R4"),
    (8270, 8289, "R8"),
    (8290, 8299, "±"),
    (8300, 8319, "R4"),
    (8320, 8339, "±"),
    (8340, 8349, "R4"),
    (8350, 8359, "±"),
    (8360, 8369, "R4"),
    (8370, 8389, "R8"),
    (8390, 8399, "R4"),
    (8400, 8429, "R8"),
    (8430, 8439, "±"),
    (8440, 8449, "R4"),
    (8450, 8459, "±"),
    (8460, 8489, "R8"),
    (8490, 8849, "±"),
    (8850, 8851, "R10"),
    (8852, 8852, "R9"),
    (8853, 8859, "R10"),
    (8860, 8899, "±"),
    (8900, 8989, "R8"),
]


def _find(number: int, table: list[tuple[int, int, str]]) -> str | None:
    return next((row for first, last, row in table if first <= number <= last), None)


def _within(number: int, ranges: tuple[tuple[int, int], ...]) -> bool:
    return any(first <= number <= last for first, last in ranges)


def balance_row(number: int) -> str | None:
    """The row of a balance account with an ordinary årsbokslut; None = part of B10."""
    return _find(number, _BALANCE)


def result_row(number: int, name: str, vat_registered: bool, balance: Decimal) -> str:
    """The row of an income or cost account (3000-8989); balance is debit minus credit."""
    if number < 3800 or 3900 <= number <= 3999:
        tax_free = not vat_registered or "momsfri" in (name or "").lower() or 3980 <= number <= 3989
        return "R2" if tax_free else "R1"
    row = _find(number, _RESULT)
    if row is None or row == "±":
        return "R4" if balance < 0 else "R8"
    return row


def _whole(amount: Decimal) -> int:
    return int(amount.quantize(Decimal("1"), rounding=ROUND_DOWN))


def ne_rows(
    balances: dict[int, Decimal], names: dict[int, str], vat_registered: bool, simplified: bool
) -> dict[str, int]:
    """R1-R11 and B1-B16 in whole kronor. Balances are debit minus credit."""
    raw: dict[str, Decimal] = dict.fromkeys(ASSET_ROWS + DEBT_ROWS + INCOME_ROWS + COST_ROWS, ZERO)
    vat = employer = ZERO
    for number, balance in balances.items():
        if not balance or number < 1000 or number >= 8990:
            continue
        if number >= 3000:
            row = result_row(number, names.get(number, ""), vat_registered, balance)
            raw[row] += -balance if row in INCOME_ROWS else balance
            continue
        if simplified and _within(number, _VAT):
            vat += balance
        elif simplified and _within(number, _EMPLOYER):
            employer += balance
        elif simplified and _within(number, _OTHER_TAX):
            raw["B8" if balance > 0 else "B14"] += abs(balance)
        else:
            row = balance_row(number)
            if row is not None:
                raw[row] += balance if row in ASSET_ROWS else -balance
    for net in (vat, employer):
        raw["B8" if net > 0 else "B14"] += abs(net)

    rows = {row: _whole(amount) for row, amount in raw.items()}
    rows["R11"] = sum(rows[r] for r in INCOME_ROWS) - sum(rows[r] for r in COST_ROWS)
    rows["B10"] = sum(rows[r] for r in ASSET_ROWS) - sum(rows[r] for r in DEBT_ROWS)
    return rows
