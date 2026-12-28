"""Purchases from other EU countries, where the buyer accounts for the VAT (omvänd moms).

The seller charges no VAT. The buyer calculates Swedish VAT on the price, as output
VAT (2614/2624/2634, box 30-32) and as input VAT (2645, box 48), and the price goes
in box 20 (goods) or 21 (services). The boxes are read from the accounts, so the
price has to be on 4515-4517 or 4535-4537. When it is booked on another account, for
example 5410, it is added there and taken away again on 4598, which is in no box.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from app.services.vat_report_service import box_for_account

DOMESTIC, EU_GOODS, EU_SERVICES = "domestic", "eu_goods", "eu_services"
RATES = (25, 12, 6)

INPUT_VAT = 2645
BALANCING = 4598
_OUTPUT_VAT = {25: 2614, 12: 2624, 6: 2634}
_PURCHASES = {EU_GOODS: {25: 4515, 12: 4516, 6: 4517}, EU_SERVICES: {25: 4535, 12: 4536, 6: 4537}}
_BOX = {EU_GOODS: "20", EU_SERVICES: "21"}

ORE = Decimal("0.01")


def is_eu(vat_type: str | None) -> bool:
    return vat_type in _PURCHASES


def purchase_account(vat_type: str | None, vat_rate: Decimal) -> int | None:
    """The account that puts a purchase in the right box, or None for a Swedish purchase."""
    return _PURCHASES[vat_type][int(vat_rate)] if is_eu(vat_type) else None


def postings(vat_type: str, lines: Iterable[tuple[int, Decimal, Decimal]]) -> list[tuple[int, Decimal]]:
    """What is booked on top of the cost, from (account number, net amount, VAT rate) per line.

    Positive amounts are debit. The amounts add up to zero.
    """
    net: dict[int, Decimal] = defaultdict(Decimal)
    elsewhere: dict[int, Decimal] = defaultdict(Decimal)  # not on an account that feeds the box
    for account_number, amount, rate in lines:
        net[int(rate)] += amount
        if box_for_account(account_number) != _BOX[vat_type]:
            elsewhere[int(rate)] += amount

    out = [(_PURCHASES[vat_type][rate], amount) for rate, amount in sorted(elsewhere.items(), reverse=True)]
    if any(elsewhere.values()):
        out.append((BALANCING, -sum(elsewhere.values())))
    for rate, amount in sorted(net.items(), reverse=True):
        vat = (amount * rate / 100).quantize(ORE, rounding=ROUND_HALF_UP)
        out += [(INPUT_VAT, vat), (_OUTPUT_VAT[rate], -vat)]
    return [(number, amount) for number, amount in out if amount]
