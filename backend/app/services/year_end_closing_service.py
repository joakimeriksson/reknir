"""Year-end closing (bokslut).

The closing is a guide in five steps: checks, adjustments, tax and result,
review, complete. Until it is completed nothing is booked: the posting plan is
computed from the ledger and the user's answers each time it is shown, so a
late entry in the books is always included.

What is booked when the closing is completed, all dated the last day of the
fiscal year in the closing series (normally B):

1. depreciation according to the fixed asset register (78xx / 12x9)
2. every accrual entered in step 2 (17xx / 29xx, semesterlöneskuld, lager)
3. särskild löneskatt on the year's pension costs (7533 / 2514; a sole trader
   7533 / 2018, since the tax is the owner's)
4. aktiebolag: periodiseringsfonder that must (sixth year) or are chosen to be
   reversed (21xx / 8819), the year's allocation (8811 / 21xx), and the income
   tax (8910 / 2512)
5. the year's result to equity: 8999 against 2099 (AB) or 2019 (enskild firma)

Then the year is closed and locked, the next year is created if needed, its
opening balances are set to this year's closing balances, and on its first day
the accruals are reversed and last year's result is moved (2099 to 2098 for an
AB; 2011-2019 to 2010 for a sole trader).

Rules from Skatteverket / BFL as used here:
- bolagsskatt 20,6 % of the taxable income rounded down to whole tens of kronor
- periodiseringsfond at most 25 % (AB) / 30 % (EF) of the surplus before the
  allocation; reversed at the latest the sixth year after; a schablonintäkt of
  statslåneräntan (at least 0,5 %) times the funds at the start of the year,
  adjusted when the year isn't twelve months, is taxed but never booked; the
  oldest fund is always reversed first, and a fund from a tax year that began
  before 2019 is taxed at 106 %, 2019-2020 at 104 %
- a sole trader books no tax and no periodiseringsfond: those are made in the
  NE appendix only
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.company import AccountingBasis, Company
from app.models.fiscal_year import FiscalYear
from app.models.fixed_asset import FixedAsset
from app.models.user import User
from app.models.verification import Verification
from app.models.year_end_closing import (
    ClosingStatus,
    YearEndAdjustment,
    YearEndClosing,
    YearEndClosingEvent,
)
from app.services import (
    account_service,
    company_forms,
    fiscal_year_service,
    fixed_asset_service,
    ledger_service,
    ne_mapping,
    reverse_charge,
    tax_accounts,
    tax_rates,
)
from app.services.ledger_service import PostingLine

ZERO = Decimal("0")
KR = Decimal("1")

STEPS = [
    (1, "check", "Kontroll"),
    (2, "adjust", "Justeringar"),
    (3, "tax", "Skatt och resultat"),
    (4, "review", "Granska"),
    (5, "complete", "Slutför"),
]


class ClosingError(ValueError):
    """The closing cannot do what was asked; the message says why, in Swedish."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _d(value) -> Decimal:
    return Decimal(value or 0)


def _kr_down(amount: Decimal) -> Decimal:
    """Whole kronor, öre dropped (as on the tax forms)."""
    return amount.quantize(KR, rounding=ROUND_DOWN)


def _kr(amount: Decimal) -> Decimal:
    return amount.quantize(KR, rounding=ROUND_HALF_UP)


def _sum_range(balances: dict[int, Decimal], first: int, last: int, exclude: tuple[int, ...] = ()) -> Decimal:
    return sum((v for n, v in balances.items() if first <= n <= last and n not in exclude), ZERO)


def _result(balances: dict[int, Decimal], first: int = 3000, last: int = 8989) -> Decimal:
    """Result (profit positive) of the result accounts in the range."""
    return -_sum_range(balances, first, last)


def _apply(balances: dict[int, Decimal], lines: list[PostingLine]) -> dict[int, Decimal]:
    out = dict(balances)
    for line in lines:
        out[line.account_number] = out.get(line.account_number, ZERO) + _d(line.debit) - _d(line.credit)
    return out


def _signed(account: int, amount: Decimal, description: str | None = None) -> PostingLine:
    return PostingLine.signed(account, amount, description)


def _month_name(d: date) -> str:
    names = [
        "januari",
        "februari",
        "mars",
        "april",
        "maj",
        "juni",
        "juli",
        "augusti",
        "september",
        "oktober",
        "november",
        "december",
    ]
    return names[d.month - 1]


def long_date(d: date) -> str:
    return f"{d.day} {_month_name(d)} {d.year}"


def user_label(user: User | None) -> str | None:
    if user is None:
        return None
    return user.full_name or user.email


# ---------------------------------------------------------------------------
# the closing record
# ---------------------------------------------------------------------------


def get_closing(db: Session, fiscal_year: FiscalYear) -> YearEndClosing | None:
    return db.query(YearEndClosing).filter(YearEndClosing.fiscal_year_id == fiscal_year.id).first()


def get_or_start(db: Session, fiscal_year: FiscalYear, user: User | None) -> YearEndClosing:
    closing = get_closing(db, fiscal_year)
    if closing is not None:
        return closing
    if fiscal_year.is_closed:
        raise ClosingError(f"Räkenskapsåret {fiscal_year.label} är redan stängt")
    closing = YearEndClosing(
        company_id=fiscal_year.company_id,
        fiscal_year_id=fiscal_year.id,
        status=ClosingStatus.IN_PROGRESS,
        current_step=1,
    )
    db.add(closing)
    db.flush()
    add_event(db, closing, "started", user)
    return closing


def add_event(
    db: Session,
    closing: YearEndClosing,
    event: str,
    user: User | None,
    reason: str | None = None,
    details: dict | None = None,
) -> None:
    db.add(
        YearEndClosingEvent(
            closing_id=closing.id,
            event=event,
            reason=reason,
            details=json.dumps(details, ensure_ascii=False, default=str) if details else None,
            user_email=user.email if user else None,
            user_name=user_label(user),
            created_at=datetime.utcnow(),
        )
    )
    db.flush()


def lock_for_booking(db: Session, closing: YearEndClosing) -> None:
    """Wait for another request booking the same closing, and see what it did. Without
    this, two at once would both find the closing open and book everything twice."""
    db.refresh(closing, with_for_update=True)


def _company_closings(db: Session, company_id: int) -> list[YearEndClosing]:
    return db.query(YearEndClosing).filter(YearEndClosing.company_id == company_id).all()


def _cutoff_closing(db: Session, verification: Verification) -> YearEndClosing | None:
    for closing in _company_closings(db, verification.company_id):
        if verification.id in closing.get_list("cutoff_verification_ids"):
            return closing
    return None


def _cutoff_invoice(db: Session, verification_id: int):
    """The invoice that a cash method cutoff entry booked."""
    from app.models.invoice import Invoice, SupplierInvoice

    for model in (Invoice, SupplierInvoice):
        invoice = db.query(model).filter(model.invoice_verification_id == verification_id).first()
        if invoice is not None:
            return invoice
    return None


def _cutoff_corrections(db: Session, closing: YearEndClosing, verification: Verification) -> list[Verification]:
    """The corrections of later payments, listed right after the invoice's own entry."""
    ids = closing.get_list("cutoff_verification_ids")
    found = []
    for vid in ids[ids.index(verification.id) + 1 :]:
        v = db.get(Verification, vid)
        if v is None:
            continue
        if v.transaction_date <= closing.fiscal_year.end_date:
            break  # the next invoice
        found.append(v)
    return found


def _is_undone_elsewhere(db: Session, original: Verification) -> bool:
    """True if reversing ``original`` also changed something outside the ledger: the asset
    register, a vinstdisposition, or what a closing has booked."""
    for closing in _company_closings(db, original.company_id):
        if original.id in closing.get_list("all_verification_ids"):
            return True
        for event in closing.events:
            if (
                event.event == "appropriation_undone"
                and json.loads(event.details or "{}").get("verification") == original.id
            ):
                return True
    credits = {(line.account.account_number, _d(line.credit)) for line in original.transaction_lines if line.credit}
    assets = db.query(FixedAsset).filter(FixedAsset.company_id == original.company_id)
    return any((a.asset_account, _d(a.acquisition_cost)) in credits for a in assets)


def check_reversal(db: Session, verification: Verification, when: date | None) -> date | None:
    """Whether a verification may be reversed on its own, and on which date.

    A closing entry is undone by reopening the year: reversed on its own, it would leave
    the closing half undone. This also goes for its entries on the next year's first day.
    """
    for closing in _company_closings(db, verification.company_id):
        if closing.status != ClosingStatus.COMPLETED:
            continue
        for name in ("verification_ids", "next_year_verification_ids", "cutoff_verification_ids"):
            if verification.id in closing.get_list(name):
                raise ClosingError(
                    f"Verifikationen hör till bokslutet för {closing.fiscal_year.label}. Öppna året igen under Bokslut "
                    "för att ändra den."
                )
    if verification.reverses_verification_id is not None:
        original = db.get(Verification, verification.reverses_verification_id)
        if (
            original is not None
            and original.fiscal_year_id == verification.fiscal_year_id
            and _is_undone_elsewhere(db, original)
        ):
            raise ClosingError(
                "Verifikationen är en rättelse som också ändrade anläggningsregistret eller bokslutet, så den kan inte "
                "rättas i sin tur. Registrera försäljningen, vinstdispositionen eller bokslutsposten på nytt i stället."
            )
    closing = _cutoff_closing(db, verification)
    if closing is None or verification.reversed_by_verification_id is not None:
        return when
    invoice = _cutoff_invoice(db, verification.id)
    if invoice is None:
        raise ClosingError(
            "Verifikationen rättar betalningen av en faktura som bokfördes vid årsskiftet. Rätta fakturans "
            "verifikation i stället, så följer den här med."
        )
    end = closing.fiscal_year.end_date
    if when is not None and when != end:
        raise ClosingError(f"En faktura som bokförts vid årsskiftet rättas på samma dag, {end.isoformat()}.")
    later = [p for p in invoice.payments if p.payment_date > end and p.verification_id is not None]
    if len(later) > len(_cutoff_corrections(db, closing, verification)):
        raise ClosingError(
            "Fakturan är betald, och betalningen är bokförd mot fordran eller skulden. Rätta den med en kreditfaktura."
        )
    return end


def undo_cutoff(db: Session, verification: Verification, user: User | None) -> None:
    """An invoice booked at the year end is reversed: it counts as not booked again, and so
    do the payments that were corrected because of it."""
    closing = _cutoff_closing(db, verification)
    invoice = _cutoff_invoice(db, verification.id)
    if closing is None or invoice is None:
        return
    undone = [verification.id]
    for correction in _cutoff_corrections(db, closing, verification):
        if correction.reversed_by_verification_id is None:
            ledger_service.create_reversal(
                db,
                correction,
                user,
                transaction_date=ledger_service.first_open_day(db, closing.company_id, correction.transaction_date),
            )
        undone.append(correction.id)
    invoice.invoice_verification_id = None
    closing.set_list(
        "cutoff_verification_ids", [i for i in closing.get_list("cutoff_verification_ids") if i not in undone]
    )
    add_event(db, closing, "cash_cutoff_undone", user, details={"verifications": undone})


def assert_editable(closing: YearEndClosing) -> None:
    if closing.status != ClosingStatus.IN_PROGRESS:
        raise ClosingError("Bokslutet är slutfört. Öppna året igen för att ändra det.")


def acknowledgements(closing: YearEndClosing) -> dict[str, dict]:
    return {a["code"]: a for a in closing.get_list("acknowledgements")}


def acknowledge(closing: YearEndClosing, code: str, note: str, user: User | None, detail: str | None = None) -> None:
    """``detail`` is the text of the warning. It has the amounts, so the warning comes
    back if they change."""
    assert_editable(closing)
    if not note or not note.strip():
        raise ClosingError("Skriv en kort förklaring till varför varningen kan kvitteras")
    items = [a for a in closing.get_list("acknowledgements") if a["code"] != code]
    items.append(
        {
            "code": code,
            "note": note.strip(),
            "user": user_label(user),
            "at": datetime.utcnow().isoformat(),
            "detail": detail,
        }
    )
    closing.set_list("acknowledgements", items)


def remove_acknowledgement(closing: YearEndClosing, code: str) -> None:
    assert_editable(closing)
    closing.set_list("acknowledgements", [a for a in closing.get_list("acknowledgements") if a["code"] != code])


# ---------------------------------------------------------------------------
# adjustments (step 2)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AdjustmentKind:
    key: str
    label: str
    description: str
    posting: str  # shown in the template card
    debit_account: int | None  # default; None = the user picks
    credit_account: int | None
    reverse_next_year: bool
    amount_is_balance: bool = False  # the amount is what the account should hold


ADJUSTMENT_KINDS: dict[str, AdjustmentKind] = {
    k.key: k
    for k in [
        AdjustmentKind(
            "prepaid_expense",
            "Förutbetald kostnad",
            "Betalt under året för något som gäller nästa år, till exempel hyra eller försäkring.",
            "D 17xx · K kostnad · återförs",
            1790,
            None,
            True,
        ),
        AdjustmentKind(
            "accrued_expense",
            "Upplupen kostnad",
            "Hör till året men faktureras först nästa år, till exempel el, telefon eller revision.",
            "D kostnad · K 29xx · återförs",
            None,
            2990,
            True,
        ),
        AdjustmentKind(
            "prepaid_income",
            "Förutbetald intäkt",
            "Kunden har betalat under året för något du levererar nästa år.",
            "D intäkt · K 2970 · återförs",
            None,
            2970,
            True,
        ),
        AdjustmentKind(
            "accrued_income",
            "Upplupen intäkt",
            "Arbete utfört under året som du fakturerar först nästa år.",
            "D 1790 · K intäkt · återförs",
            1790,
            None,
            True,
        ),
        AdjustmentKind(
            "vacation_pay",
            "Semesterlöneskuld",
            "Intjänad semester som inte tagits ut. Sociala avgifter läggs till automatiskt.",
            "D 7090 · K 2920 · + 7519/2940",
            7090,
            2920,
            False,
            amount_is_balance=True,
        ),
        AdjustmentKind(
            "inventory",
            "Varulager",
            "Lagrets värde vid årets slut enligt inventeringen. Bara förändringen bokförs.",
            "1460 Lager · 4960 Förändring",
            1460,
            4960,
            False,
            amount_is_balance=True,
        ),
        AdjustmentKind(
            "other",
            "Annan justering",
            "Egen kontering, till exempel en rättelse som hör till bokslutet.",
            "D valfritt · K valfritt",
            None,
            None,
            False,
        ),
    ]
}

VACATION_SOCIAL_FEE_ACCOUNTS = (7519, 2940)

# Where a stock is kept, and the account its change is booked on (BAS 14xx/49xx)
STOCK_ACCOUNTS = {1410: 4910, 1420: 4920, 1440: 4940, 1450: 4950, 1460: 4960}
DEFAULT_STOCK_ACCOUNT = 1460


def suggested_stock_account(balances: dict[int, Decimal], taken: set[int] = frozenset()) -> int:
    """The stock account the company already uses; 1460 when there is none. ``taken`` are
    the accounts that have an adjustment."""
    used = [n for n in STOCK_ACCOUNTS if balances.get(n) and n not in taken]
    return max(used, key=lambda n: abs(balances[n])) if used else DEFAULT_STOCK_ACCOUNT


def accrual_help(profile: company_forms.CompanyFormProfile | None, limit: int) -> str:
    """When a small amount does not have to be accrued (the same text in step 2 and the dialog)."""
    if profile is not None and profile.follows_k2:
        return (
            f"Är fakturan eller avtalet på mindre än {_kr_text(limit)} behöver du inte periodisera (K2). Gränsen gäller "
            "hela fakturan, inte den del du flyttar till nästa år. Blir skillnaden stor när du räknar ihop alla små "
            "poster ska de periodiseras ändå."
        )
    return (
        f"Är fakturan på högst {_kr_text(limit)} behöver du inte periodisera. Gränsen gäller hela fakturan, inte den del "
        "du flyttar till nästa år. Räntor räknas ihop."
    )


def validate_adjustment(adj: YearEndAdjustment) -> None:
    kind = ADJUSTMENT_KINDS.get(adj.kind)
    if kind is None:
        raise ClosingError(f"Okänd typ av justering: {adj.kind}")
    if not adj.description or not adj.description.strip():
        raise ClosingError("Skriv en beskrivning")
    for account in (adj.debit_account, adj.credit_account):
        if not (1000 <= account <= 8989):
            raise ClosingError(f"Konto {account} kan inte användas i en justering")
        if 2600 <= account <= 2699:
            raise ClosingError(
                f"Konto {account} är ett momskonto. Bokslutets poster får inte ändra momsen: bokför en vanlig "
                "verifikation i en öppen momsperiod."
            )
        if account >= 8900:
            raise ClosingError(
                f"Konto {account} är ett skattekonto. Skatten räknas ut i steget Skatt och resultat och bokförs "
                "när bokslutet slutförs."
            )
    if adj.debit_account == adj.credit_account:
        raise ClosingError("Debet- och kreditkonto måste vara olika")
    amount = _d(adj.amount)
    if amount < 0 or (amount == 0 and not kind.amount_is_balance):
        raise ClosingError("Ange ett belopp större än noll")
    if adj.kind in ("prepaid_expense", "accrued_income") and adj.debit_account >= 3000:
        raise ClosingError("Debetkontot ska vara ett balanskonto, till exempel 17xx")
    if adj.kind in ("accrued_expense", "prepaid_income") and adj.credit_account >= 3000:
        raise ClosingError("Kreditkontot ska vara ett balanskonto, till exempel 29xx")
    if adj.kind in ("prepaid_expense",) and adj.credit_account < 3000:
        raise ClosingError("Kreditkontot ska vara ett kostnadskonto")
    if adj.kind in ("accrued_expense",) and adj.debit_account < 3000:
        raise ClosingError("Debetkontot ska vara ett kostnadskonto")
    if adj.kind == "prepaid_income" and adj.debit_account < 3000:
        raise ClosingError("Debetkontot ska vara ett intäktskonto")
    if adj.kind == "accrued_income" and adj.credit_account < 3000:
        raise ClosingError("Kreditkontot ska vara ett intäktskonto")
    if adj.kind == "inventory" and STOCK_ACCOUNTS.get(adj.debit_account) != adj.credit_account:
        pairs = ", ".join(f"{stock}/{change}" for stock, change in STOCK_ACCOUNTS.items())
        raise ClosingError(f"Lagret bokförs på något av kontoparen {pairs}")


def adjustment_lines(
    adj: YearEndAdjustment, balances: dict[int, Decimal], rates: tax_rates.TaxRates
) -> list[PostingLine]:
    """The lines an adjustment books, given the balances before it."""
    amount = _d(adj.amount)
    if adj.kind == "vacation_pay":
        # the liability on 2920 should become `amount`: book the change
        current = -balances.get(adj.credit_account, ZERO)
        change = amount - current
        if change == 0:
            return []
        social = _kr(change * rates.employer_contribution_rate)
        lines = [_signed(adj.debit_account, change, adj.description), _signed(adj.credit_account, -change)]
        if social:
            fee_cost, fee_liability = VACATION_SOCIAL_FEE_ACCOUNTS
            lines += [
                _signed(fee_cost, social, "Sociala avgifter på semesterlöneskulden"),
                _signed(fee_liability, -social),
            ]
        return lines
    if adj.kind == "inventory":
        current = balances.get(adj.debit_account, ZERO)
        change = amount - current
        if change == 0:
            return []
        return [_signed(adj.debit_account, change, adj.description), _signed(adj.credit_account, -change)]
    return [
        PostingLine(adj.debit_account, debit=amount, description=adj.description),
        PostingLine(adj.credit_account, credit=amount, description=adj.description),
    ]


def result_effect(lines: list[PostingLine]) -> Decimal:
    """How much the lines change the year's result (profit positive)."""
    return -sum(
        (_d(line.debit) - _d(line.credit) for line in lines if 3000 <= line.account_number <= 8989),
        ZERO,
    )


# ---------------------------------------------------------------------------
# periodiseringsfonder
# ---------------------------------------------------------------------------


def fund_year(account_number: int, tax_year: int) -> int | None:
    """The tax year a fund on 2120-2129 was allocated in: the year with the
    account's last digit among ``tax_year`` and the nine before it (a fund lives
    at most six years, so the digit is unique)."""
    if not account_service.is_periodiseringsfond_account(account_number):
        return None
    digit = account_number % 10
    for year in range(tax_year, tax_year - 10, -1):
        if year % 10 == digit:
            return year
    return None


def fund_tax_year_start(year: int, spans: list[tuple[date, date]], current_end: date) -> tuple[date, bool]:
    """The first day of the tax year a fund was allocated in, and whether it is certain.

    A fund is named after the year its fiscal year ends in. A year that isn't in
    Reknir is assumed to follow the current year's layout; that is uncertain when
    a calendar year would give another uplift.
    """
    starts = [start for start, end in spans if end.year == year]
    if starts:
        return min(starts), True
    first_day = current_end + timedelta(days=1)
    calendar_year = date(year, 1, 1)
    if (first_day.month, first_day.day) == (1, 1):
        return calendar_year, True
    assumed = date(year - 1, first_day.month, first_day.day)
    same = tax_rates.fund_uplift_rate(assumed) == tax_rates.fund_uplift_rate(calendar_year)
    return assumed, same


@dataclass
class Fund:
    account_number: int
    name: str
    year: int | None
    opening: Decimal  # at the start of the year
    balance: Decimal  # now, before the closing
    reverse_by_year: int | None
    mandatory: bool
    reverse: bool = False
    reversible: bool = True  # this year's own allocation is not
    uplift_rate: Decimal = ZERO
    year_start_known: bool = True

    def as_dict(self) -> dict:
        return {
            "account_number": self.account_number,
            "name": self.name,
            "year": self.year,
            "opening": self.opening,
            "balance": self.balance,
            "reverse_by_year": self.reverse_by_year,
            "mandatory": self.mandatory,
            "reverse": self.reverse,
            "reversible": self.reversible,
            "uplift_rate": self.uplift_rate,
        }


def existing_funds(
    opening: dict[int, Decimal],
    balances: dict[int, Decimal],
    names: dict[int, str],
    current_end: date,
    spans: list[tuple[date, date]],
) -> list[Fund]:
    """The company's funds, the oldest first."""
    tax_year = current_end.year
    funds = []
    for number in sorted(set(opening) | set(balances)):
        if not (2110 <= number <= 2139):
            continue
        balance = -balances.get(number, ZERO)
        start = -opening.get(number, ZERO)
        if balance <= 0 and start <= 0:
            continue
        year = fund_year(number, tax_year)
        reverse_by = year + 6 if year is not None else None
        uplift, known = ZERO, True
        if year is not None:
            started, known = fund_tax_year_start(year, spans, current_end)
            uplift = tax_rates.fund_uplift_rate(started)
        funds.append(
            Fund(
                account_number=number,
                name=names.get(number) or account_service.default_name(number),
                year=year,
                opening=start,
                balance=balance,
                reverse_by_year=reverse_by,
                mandatory=reverse_by is not None and reverse_by <= tax_year and balance > 0,
                reversible=balance > 0 and year != tax_year,
                uplift_rate=uplift,
                year_start_known=known,
            )
        )
    return sorted(funds, key=lambda f: (f.year or 0, f.account_number))


def mark_reversals(funds: list[Fund], voluntary: set[int]) -> None:
    """Decide which funds are reversed: those that must, and the chosen ones.

    "Den äldsta periodiseringsfonden ska alltid återföras först" (Skatteverket),
    so a chosen fund only counts when every older one is reversed as well.
    """
    older_remains = False
    for fund in funds:
        if not fund.reversible:
            continue
        chosen = fund.account_number in voluntary and not older_remains
        fund.reverse = fund.mandatory or chosen
        older_remains = older_remains or not fund.reverse


def check_reversal_order(db: Session, fiscal_year: FiscalYear, chosen: list[int]) -> None:
    accounts = _accounts_by_number(db, fiscal_year)
    funds = existing_funds(
        {n: _d(a.opening_balance) for n, a in accounts.items()},
        fiscal_year_service.closing_balances(db, fiscal_year),
        {n: a.name for n, a in accounts.items()},
        fiscal_year.end_date,
        _fiscal_year_spans(db, fiscal_year.company_id),
    )
    mark_reversals(funds, set(chosen))
    if any(f.account_number in chosen and f.reversible and not f.reverse for f in funds):
        raise ClosingError("Den äldsta periodiseringsfonden måste återföras först.")


def _fiscal_year_spans(db: Session, company_id: int) -> list[tuple[date, date]]:
    return [
        (fy.start_date, fy.end_date) for fy in db.query(FiscalYear).filter(FiscalYear.company_id == company_id).all()
    ]


# ---------------------------------------------------------------------------
# tax adjustments and särskild löneskatt
# ---------------------------------------------------------------------------


def _tax_adjustments(closing: YearEndClosing, accounts: dict[int, Account], balances: dict[int, Decimal]) -> dict:
    """Costs that are not deductible and income that is not taxable: what the
    accounts show, less the accounts the user left out, plus what the user added."""
    excluded = set(closing.get_list("excluded_tax_accounts"))
    nd_rows = tax_accounts.non_deductible_accounts(accounts, balances, excluded)
    tf_rows = tax_accounts.tax_free_accounts(accounts, balances, excluded)
    nd_extra, tf_extra = _d(closing.non_deductible_extra), _d(closing.tax_free_extra)
    return {
        "non_deductible": max(tax_accounts.included_sum(nd_rows) + nd_extra, ZERO),
        "non_deductible_extra": nd_extra,
        "non_deductible_accounts": nd_rows,
        "tax_free": max(tax_accounts.included_sum(tf_rows) + tf_extra, ZERO),
        "tax_free_extra": tf_extra,
        "tax_free_accounts": tf_rows,
    }


# Premiums for tjänstepension, and where särskild löneskatt on them is booked
PENSION_COST_ACCOUNTS = (7410, 7419)
BOOKED_PENSION_TAX_ACCOUNTS = (7530, 7532, 7533)
# Booked month by month in whole kronor, the tax may drift by a few kronor
PENSION_TAX_TOLERANCE = Decimal("10")


def pension_tax(closing: YearEndClosing, balances: dict[int, Decimal]) -> dict | None:
    """Särskild löneskatt on the year's pension costs; None when there are none."""
    detected = max(_sum_range(balances, *PENSION_COST_ACCOUNTS), ZERO)
    overridden = closing.pension_base_override is not None
    if not overridden and not any(balances.get(n) for n in range(7400, 7500)):
        return None
    base = _d(closing.pension_base_override) if overridden else detected
    tax = _kr(base * tax_rates.PENSION_TAX_RATE)
    # a credit, such as a correction of last year's tax, is not this year's tax
    booked = max(sum((balances.get(n, ZERO) for n in BOOKED_PENSION_TAX_ACCOUNTS), ZERO), ZERO)
    remaining = tax - booked
    if remaining < 0 or (booked and remaining <= PENSION_TAX_TOLERANCE):
        to_book = ZERO
    else:
        to_book = _kr(remaining)
    return {
        "base": base,
        "base_auto": detected,
        "base_overridden": overridden,
        "rate": tax_rates.PENSION_TAX_RATE,
        "tax": tax,
        "booked_before": booked,
        "to_book": to_book,
        "overbooked": -remaining if remaining < -PENSION_TAX_TOLERANCE else ZERO,
    }


# ---------------------------------------------------------------------------
# the posting plan and the tax computation
# ---------------------------------------------------------------------------


@dataclass
class PlannedEntry:
    key: str
    description: str
    transaction_date: date
    year: str  # "closing" | "next"
    lines: list[PostingLine]
    source: dict = field(default_factory=dict)

    @property
    def amount(self) -> Decimal:
        return sum((_d(line.debit) for line in self.lines), ZERO)


@dataclass
class Plan:
    fiscal_year: FiscalYear
    profile: company_forms.CompanyFormProfile | None
    rates: tax_rates.TaxRates
    entries: list[PlannedEntry]
    result_before_closing: Decimal
    depreciation: Decimal
    adjustments_effect: Decimal
    result_after_adjustments: Decimal
    funds: list[Fund]
    tax: dict  # the tax computation (AB) or the NE computation (EF)
    final_result: Decimal
    balances_after: dict[int, Decimal]
    adjustment_effects: dict[int, Decimal]
    pending_depreciation: list
    notes: list[str]

    @property
    def closing_entries(self) -> list[PlannedEntry]:
        return [e for e in self.entries if e.year == "closing"]

    @property
    def next_year_entries(self) -> list[PlannedEntry]:
        return [e for e in self.entries if e.year == "next"]


def _accounts_by_number(db: Session, fiscal_year: FiscalYear) -> dict[int, Account]:
    return {a.account_number: a for a in db.query(Account).filter(Account.fiscal_year_id == fiscal_year.id)}


def previous_loss(db: Session, fiscal_year: FiscalYear) -> Decimal:
    """Unused tax loss from the previous year's closing made in Reknir, if any."""
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    if previous is None:
        return ZERO
    closing = get_closing(db, previous)
    if closing is None or closing.status != ClosingStatus.COMPLETED:
        return ZERO
    summary = closing.get_summary()
    return _d(summary.get("tax", {}).get("loss_carried_forward"))


def _previous_completed_label(db: Session, fiscal_year: FiscalYear) -> str | None:
    """Last year's label, when its closing was made in Reknir and gives R24 and R40."""
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    closing = get_closing(db, previous) if previous else None
    return previous.label if closing is not None and closing.status == ClosingStatus.COMPLETED else None


def previous_ne_deduction(db: Session, fiscal_year: FiscalYear) -> Decimal:
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    if previous is None:
        return ZERO
    closing = get_closing(db, previous)
    if closing is None or closing.status != ClosingStatus.COMPLETED:
        return ZERO
    return _d(closing.get_summary().get("tax", {}).get("ne", {}).get("R43"))


def moved_in_next_year(
    db: Session, next_year: FiscalYear | None, profile: company_forms.CompanyFormProfile
) -> dict[int, Decimal]:
    """What has already been moved off the carry accounts in the next year, by hand.

    Only transfers within equity count (2099 against 2098, 2013 against 2010): a
    sole trader's own withdrawals in the new year are posted against the bank.
    A closing that has been reversed cancels itself out.
    """
    from app.models.verification import TransactionLine

    if next_year is None:
        return {}
    first, last = profile.carry_accounts
    by_verification: dict[int, list[tuple[int, Decimal]]] = defaultdict(list)
    rows = (
        db.query(TransactionLine.verification_id, Account.account_number, TransactionLine.debit, TransactionLine.credit)
        .join(Account, Account.id == TransactionLine.account_id)
        .join(Verification, Verification.id == TransactionLine.verification_id)
        .filter(Verification.fiscal_year_id == next_year.id)
    )
    for verification_id, number, debit, credit in rows:
        by_verification[verification_id].append((number, _d(debit) - _d(credit)))
    moved: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for lines in by_verification.values():
        if all(2000 <= number <= 2099 for number, _ in lines):
            for number, amount in lines:
                if first <= number <= last:
                    moved[number] += amount
    return {number: amount for number, amount in moved.items() if amount}


def left_to_carry(balance: Decimal, moved: Decimal, is_result: bool) -> Decimal:
    """The part of a balance that the closing still has to move. The result account
    ends at zero whatever was moved by hand. For a sole trader's private accounts a
    larger transfer has also moved the new year's own amounts, so nothing is left."""
    left = balance + moved
    if is_result:
        return left
    return left if left * balance > 0 else ZERO


def build_plan(db: Session, company: Company, fiscal_year: FiscalYear, closing: YearEndClosing) -> Plan:
    profile = company_forms.get_profile(company)
    rates = tax_rates.rates_for_fiscal_year_end(fiscal_year.end_date)
    tax_year = fiscal_year.end_date.year
    end = fiscal_year.end_date
    next_start = end + timedelta(days=1)
    notes: list[str] = []

    accounts = _accounts_by_number(db, fiscal_year)
    names = {n: a.name for n, a in accounts.items()}
    opening = {n: _d(a.opening_balance) for n, a in accounts.items()}
    balances = fiscal_year_service.closing_balances(db, fiscal_year)
    result_before = _result(balances)

    entries: list[PlannedEntry] = []

    # 1. depreciation from the asset register
    pending = fixed_asset_service.pending_depreciation(db, company.id, fiscal_year)
    depreciation = sum((amount for _, amount in pending), ZERO)
    if pending:
        entries.append(
            PlannedEntry(
                "depreciation",
                "Avskrivningar enligt plan",
                end,
                "closing",
                fixed_asset_service.depreciation_posting_lines(pending),
            )
        )
    current = _apply(balances, [line for e in entries for line in e.lines])

    # 2. adjustments
    adjustment_effects: dict[int, Decimal] = {}
    for adj in closing.adjustments:
        lines = adjustment_lines(adj, current, rates)
        adjustment_effects[adj.id] = result_effect(lines)
        if not lines:
            continue
        entries.append(PlannedEntry(f"adjustment:{adj.id}", adj.description, end, "closing", lines, {"id": adj.id}))
        current = _apply(current, lines)
        if adj.reverse_next_year:
            reversed_lines = [
                PostingLine(line.account_number, debit=line.credit, credit=line.debit, description=line.description)
                for line in lines
            ]
            entries.append(
                PlannedEntry(
                    f"reverse:{adj.id}",
                    f"Återföring: {adj.description}",
                    next_start,
                    "next",
                    reversed_lines,
                    {"id": adj.id},
                )
            )
    adjustments_effect = sum(adjustment_effects.values(), ZERO)
    result_after_adjustments = _result(current, 3000, 8799)

    # 3. särskild löneskatt on pension costs
    pension = pension_tax(closing, current) if profile is not None else None
    if pension and pension["to_book"]:
        label = "Särskild löneskatt på pensionskostnader"
        lines = [
            PostingLine(7533, debit=pension["to_book"], description=label),
            PostingLine(profile.pension_tax_account, credit=pension["to_book"], description=label),
        ]
        entries.append(PlannedEntry("pension_tax", label, end, "closing", lines))
        current = _apply(current, lines)
    if pension and pension["overbooked"]:
        notes.append(
            f"Den bokförda särskilda löneskatten är {pension['overbooked']:.0f} kr högre än 24,26 % av "
            "pensionskostnaderna. Kontrollera bokföringen, eller ändra underlaget."
        )

    funds = existing_funds(opening, current, names, end, _fiscal_year_spans(db, company.id))
    tax: dict = {}

    if profile is not None and profile.periodiseringsfond_in_books:
        # 4a. reversals of periodiseringsfonder
        mark_reversals(funds, set(closing.get_list("voluntary_reversals")))
        uplift = ZERO
        for fund in funds:
            # also what was returned by hand during the year
            returned = max(fund.opening - fund.balance, ZERO) + (fund.balance if fund.reverse else ZERO)
            uplift += _kr_down(returned * fund.uplift_rate)
            if returned and not fund.year_start_known:
                notes.append(
                    f"Reknir vet inte när räkenskapsåret för {fund.name} började. Uppräkningen är "
                    f"{fund.uplift_rate * 100:.0f} %. Kontrollera den mot Skatteverkets sida om periodiseringsfonder."
                )
            if not fund.reverse:
                continue
            label = f"Återföring av periodiseringsfond {fund.year}" if fund.year else f"Återföring av {fund.name}"
            lines = [
                PostingLine(fund.account_number, debit=fund.balance, description=label),
                PostingLine(8819, credit=fund.balance, description=label),
            ]
            entries.append(
                PlannedEntry(f"fund_reversal:{fund.account_number}", label, end, "closing", lines, fund.as_dict())
            )
            current = _apply(current, lines)

        # 4b. the tax computation
        dispositions = _result(current, 8800, 8899)
        existing_allocation = _sum_range(current, 8810, 8811)  # booked by hand this year (debit)
        existing_allocation = max(existing_allocation, ZERO)
        pension_effect = pension["to_book"] if pension else ZERO
        result_before_allocation = result_after_adjustments - pension_effect + dispositions + existing_allocation

        adjustments = _tax_adjustments(closing, accounts, current)
        non_deductible, tax_free = adjustments["non_deductible"], adjustments["tax_free"]
        loss_auto = previous_loss(db, fiscal_year)
        loss = _d(closing.previous_loss_override) if closing.previous_loss_override is not None else loss_auto
        funds_at_start = sum((f.opening for f in funds), ZERO)
        schablon = tax_rates.fund_schablon_income(funds_at_start, rates, fiscal_year.start_date, end)

        taxable_before_allocation = _kr_down(
            result_before_allocation + non_deductible - tax_free + schablon + uplift - loss
        )
        max_allocation = (
            _kr_down(taxable_before_allocation * profile.periodiseringsfond_max_rate)
            if taxable_before_allocation > 0
            else ZERO
        )
        if closing.pfond_choice == "none":
            allocation = ZERO
        elif closing.pfond_choice == "custom":
            allocation = min(max(_kr_down(_d(closing.pfond_amount)), ZERO), max_allocation)
        else:
            allocation = max_allocation
        # What is booked by hand stays booked, so it is deducted as well (up to the limit)
        chosen_allocation = allocation
        allocation = max(allocation, min(existing_allocation, max_allocation))
        new_allocation = allocation - existing_allocation
        fund_account = account_service.periodiseringsfond_account(tax_year)
        if new_allocation > 0:
            label = f"Avsättning till periodiseringsfond {tax_year}"
            lines = [
                PostingLine(8811, debit=new_allocation, description=label),
                PostingLine(fund_account, credit=new_allocation, description=label),
            ]
            entries.append(PlannedEntry("fund_allocation", label, end, "closing", lines))
            current = _apply(current, lines)
        elif chosen_allocation < existing_allocation:
            notes.append(
                "Mer än det valda beloppet är redan avsatt till periodiseringsfond för hand. "
                "Rätta den verifikationen om avsättningen ska minska."
            )
        if existing_allocation > max_allocation:
            notes.append(
                f"Avsättningen som är bokförd för hand är större än den högsta tillåtna ({_kr_text(max_allocation)}). "
                "Bara den tillåtna delen är avdragen i skatteberäkningen."
            )

        taxable = taxable_before_allocation - allocation
        tax_base = tax_rates.round_down_to_ten(taxable) if taxable > 0 else ZERO
        tax_total = tax_rates.corporate_tax(taxable, rates) if taxable > 0 else ZERO
        booked_tax = _sum_range(current, 8900, 8989)
        new_tax = tax_total - booked_tax
        if new_tax:
            label = "Skatt på årets resultat"
            lines = [_signed(8910, new_tax, label), _signed(2512, -new_tax, label)]
            entries.append(PlannedEntry("tax", label, end, "closing", lines))
            current = _apply(current, lines)
        if booked_tax:
            notes.append(
                f"Skatt på {booked_tax:.0f} kr är redan bokförd på 89xx. Bokslutet bokför bara skillnaden mot den "
                "beräknade skatten."
            )

        tax = {
            "kind": "INK2",
            "result_after_adjustments": result_after_adjustments,
            "fund_reversals": _result(current, 8819, 8819),
            "other_dispositions": dispositions + existing_allocation - _result(current, 8819, 8819),
            "pension_tax": pension,
            **adjustments,
            "previous_loss": loss,
            "previous_loss_auto": loss_auto,
            "previous_loss_overridden": closing.previous_loss_override is not None,
            "funds_at_start": funds_at_start,
            "schablon_rate": rates.schablon_rate,
            "schablon": schablon,
            "schablon_months": tax_rates.months_in_year(fiscal_year.start_date, end),
            "uplift": uplift,
            "taxable_before_allocation": taxable_before_allocation,
            "max_allocation": max_allocation,
            "allocation": allocation,
            "allocation_not_deductible": max(existing_allocation - allocation, ZERO),
            "allocation_choice": closing.pfond_choice,
            "fund_account": fund_account,
            "taxable": taxable,
            "tax_base": tax_base,
            "tax_rate": rates.corporate_tax_rate,
            "tax": tax_total,
            "booked_tax_before": booked_tax,
            "loss_carried_forward": -taxable if taxable < 0 else ZERO,
            "rates_estimated": rates.estimated,
        }

    # 5. the result to equity
    final_result = _result(current)
    if profile is not None and final_result:
        lines = [
            _signed(8999, final_result, "Årets resultat"),
            _signed(profile.result_account, -final_result, "Årets resultat"),
        ]
        entries.append(PlannedEntry("result", "Årets resultat", end, "closing", lines))
        current = _apply(current, lines)

    # 6. the next year's first day: move the result (and a sole trader's private accounts)
    if profile is not None:
        first, last = profile.carry_accounts
        next_year = fiscal_year_service.following_fiscal_year(db, fiscal_year)
        moved = moved_in_next_year(db, next_year, profile)
        carry_lines = []
        total = ZERO
        already = []
        for number in range(first, last + 1):
            balance = current.get(number, ZERO)
            if not balance:
                continue
            left = left_to_carry(balance, moved.get(number, ZERO), number == profile.result_account)
            if left != balance:
                already.append(number)
            if left:
                carry_lines.append(_signed(number, -left))
                total += left
        if already:
            notes.append(
                f"Saldot på {', '.join(map(str, already))} är redan flyttat i {next_year.label}, helt eller delvis. "
                + ("Bokslutet flyttar bara det som återstår." if carry_lines else "Bokslutet flyttar inget mer.")
            )
        if carry_lines:
            if total:
                carry_lines.append(_signed(profile.carried_result_account, total))
            if profile.carry_accounts == (profile.result_account, profile.result_account):
                description = (
                    f"Årets resultat {fiscal_year.label} förs till {profile.carried_result_account_name.lower()}"
                )
            else:
                description = "Föregående års uttag, insättningar och resultat förs till eget kapital"
            entries.append(PlannedEntry("carry_result", description, next_start, "next", carry_lines))

    if profile is not None and not profile.books_income_tax:
        tax = ne_computation(db, company, fiscal_year, closing, accounts, current, rates)
        tax["pension_tax"] = pension

    return Plan(
        fiscal_year=fiscal_year,
        profile=profile,
        rates=rates,
        entries=entries,
        result_before_closing=result_before,
        depreciation=depreciation,
        adjustments_effect=adjustments_effect,
        result_after_adjustments=result_after_adjustments,
        funds=funds,
        tax=tax,
        final_result=final_result,
        balances_after=current,
        adjustment_effects=adjustment_effects,
        pending_depreciation=pending,
        notes=notes,
    )


def ne_computation(
    db: Session,
    company: Company,
    fiscal_year: FiscalYear,
    closing: YearEndClosing,
    accounts: dict[int, Account],
    balances_after: dict[int, Decimal],
    rates: tax_rates.TaxRates,
) -> dict:
    """The sole trader's tax adjustments for the NE appendix (nothing of it is booked)."""
    adjustments = _tax_adjustments(closing, accounts, balances_after)
    turnover = -_sum_range(balances_after, 3000, 3799)
    suggested_simplified = turnover <= tax_rates.SIMPLIFIED_ACCOUNTS_TURNOVER
    simplified = closing.ne_simplified_accounts if closing.ne_simplified_accounts is not None else suggested_simplified
    names = {n: a.name for n, a in accounts.items()}
    # R12 is R11 carried over, so it is the sum of the form's own rows
    r12 = Decimal(ne_mapping.ne_rows(balances_after, names, company.is_vat_registered, simplified)["R11"])
    r13 = _kr_down(adjustments["non_deductible"])
    r14 = _kr_down(adjustments["tax_free"])
    r17 = r12 + r13 - r14
    loss_auto = previous_loss(db, fiscal_year)
    r24 = _kr_down(_d(closing.previous_loss_override) if closing.previous_loss_override is not None else loss_auto)
    r29 = r17 - r24
    r32 = _kr_down(_d(closing.ne_fund_reversal))
    r33 = r29 + r32
    max_allocation = _kr_down(r33 * Decimal("0.30")) if r33 > 0 else ZERO
    if closing.pfond_choice == "none":
        r34 = ZERO
    elif closing.pfond_choice == "custom":
        r34 = min(max(_kr_down(_d(closing.pfond_amount)), ZERO), max_allocation)
    else:
        r34 = max_allocation
    r35 = r33 - r34
    r40_auto = previous_ne_deduction(db, fiscal_year)
    r40 = _kr_down(
        _d(closing.ne_previous_self_employment_deduction)
        if closing.ne_previous_self_employment_deduction is not None
        else r40_auto
    )
    r41 = _kr_down(_d(closing.ne_assessed_contributions))
    r42 = r35 + r40 - r41
    suggested = tax_rates.suggested_contribution_category(
        company_forms.owner_birth_year(company.org_number), fiscal_year.end_date.year
    )
    category = tax_rates.CONTRIBUTION_CATEGORIES[closing.ne_contribution_category or suggested or "full"]
    passive = category.key == "passive"
    r43 = tax_rates.contribution_deduction(r42, category)
    surplus = r42 - r43
    if surplus >= 0:
        ink1 = {
            "row": "R47",
            "point": "10.3" if passive else "10.1",
            "label": f"Överskott av {'passiv' if passive else 'aktiv'} näringsverksamhet",
        }
    else:
        ink1 = {
            "row": "R48",
            "point": "10.4" if passive else "10.2",
            "label": f"Underskott av {'passiv' if passive else 'aktiv'} näringsverksamhet",
        }
    return {
        "kind": "NE",
        **adjustments,
        "simplified_accounts": {
            "value": simplified,
            "suggested": suggested_simplified,
            "turnover": turnover,
            "limit": tax_rates.SIMPLIFIED_ACCOUNTS_TURNOVER,
        },
        "previous_loss": r24,
        "previous_loss_auto": loss_auto,
        "previous_loss_overridden": closing.previous_loss_override is not None,
        "max_allocation": max_allocation,
        "allocation": r34,
        "allocation_choice": closing.pfond_choice,
        "contribution_category": {
            "key": category.key,
            "source": "chosen" if closing.ne_contribution_category else "birth_year" if suggested else "default",
            "suggested": suggested or "full",
            "deduction_rate": category.deduction_rate,
            "below_floor": ZERO < r42 < tax_rates.CONTRIBUTION_FLOOR,
        },
        "contribution_categories": [
            {"key": c.key, "label": c.label, "contribution_rate": c.contribution_rate}
            for c in tax_rates.CONTRIBUTION_CATEGORIES.values()
        ],
        "ink1": ink1,
        "ne_from_previous_closing": _previous_completed_label(db, fiscal_year),
        "ne_overridden": {
            "R24": closing.previous_loss_override is not None,
            "R32": closing.ne_fund_reversal is not None,
            "R40": closing.ne_previous_self_employment_deduction is not None,
            "R41": closing.ne_assessed_contributions is not None,
        },
        "loss_carried_forward": -surplus if surplus < 0 else ZERO,
        "rates_estimated": rates.estimated,
        "ne": {
            "R12": r12,
            "R13": r13,
            "R14": r14,
            "R17": r17,
            "R24": r24,
            "R29": r29,
            "R32": r32,
            "R33": r33,
            "R34": r34,
            "R35": r35,
            "R40": r40,
            "R40_auto": r40_auto,
            "R41": r41,
            "R42": r42,
            "R43": r43,
            "R47": surplus if surplus > 0 else ZERO,
            "R48": -surplus if surplus < 0 else ZERO,
        },
    }


# ---------------------------------------------------------------------------
# series
# ---------------------------------------------------------------------------


def _closing_verification_ids(db: Session, company_id: int) -> set[int]:
    ids: set[int] = set()
    for closing in db.query(YearEndClosing).filter(YearEndClosing.company_id == company_id):
        ids |= set(closing.get_list("all_verification_ids"))
    return ids


def series_for_year(db: Session, company_id: int, fiscal_year_id: int, preferred: str = "B") -> str:
    """B, unless B is used by something else in the year (e.g. after an import from
    another program); then the first letter after it that is free."""
    ours = _closing_verification_ids(db, company_id)
    used: dict[str, list[int]] = defaultdict(list)
    for vid, series in db.query(Verification.id, Verification.series).filter(
        Verification.company_id == company_id, Verification.fiscal_year_id == fiscal_year_id
    ):
        used[series].append(vid)
    candidates = [preferred] + [chr(c) for c in range(ord(preferred) + 1, ord("Z") + 1)]
    for letter in candidates:
        if all(vid in ours for vid in used.get(letter, [])):
            return letter
    raise ClosingError("Hittar ingen ledig verifikationsserie för bokslutet")


def closing_series(db: Session, closing: YearEndClosing) -> str:
    if not closing.series:
        closing.series = series_for_year(db, closing.company_id, closing.fiscal_year_id)
    return closing.series


def _remember(closing: YearEndClosing, field_name: str, verification_ids: list[int]) -> None:
    closing.set_list(field_name, closing.get_list(field_name) + verification_ids)
    closing.set_list("all_verification_ids", closing.get_list("all_verification_ids") + verification_ids)


# ---------------------------------------------------------------------------
# balances against documents (avstämning) and the checklist
# ---------------------------------------------------------------------------

TAX_ACCOUNT = 1630


def reconciliation_rows(
    db: Session, fiscal_year: FiscalYear, closing: YearEndClosing | None, balances: dict[int, Decimal]
) -> list[dict]:
    """Cash, bank (19xx) and tax account (1630) with the balance per the books and
    per the document the user typed in. An account is listed if it has a balance,
    has been used during the year, or a document balance has been entered."""
    from app.models.verification import TransactionLine

    accounts = _accounts_by_number(db, fiscal_year)
    entered = {r.account_number: r for r in (closing.reconciliations if closing else [])}
    used = {
        number
        for (number,) in db.query(Account.account_number)
        .join(TransactionLine, TransactionLine.account_id == Account.id)
        .filter(Account.fiscal_year_id == fiscal_year.id)
        .distinct()
    }
    rows = []
    for number in sorted(n for n in accounts if 1900 <= n <= 1999 or n == TAX_ACCOUNT):
        if not (balances.get(number) or number in entered or number in used):
            continue
        ledger = balances.get(number, ZERO)
        record = entered.get(number)
        statement = _d(record.statement_balance) if record and record.statement_balance is not None else None
        if number == TAX_ACCOUNT:
            kind, source = "tax_account", "Skattekontot hos Skatteverket"
        elif number == 1910:
            kind, source = "cash", "Kassaräkning"
        else:
            kind, source = "bank", "Bankens kontoutdrag"
        rows.append(
            {
                "account_number": number,
                "name": accounts[number].name,
                "kind": kind,
                "source": source,
                "ledger_balance": ledger,
                "statement_balance": statement,
                "difference": (statement - ledger) if statement is not None else None,
                "status": "missing" if statement is None else ("ok" if statement == ledger else "differs"),
                "note": record.note if record else None,
                "updated_by": record.updated_by if record else None,
            }
        )
    return rows


def set_reconciliation(
    db: Session,
    closing: YearEndClosing,
    account_number: int,
    statement_balance: Decimal | None,
    note: str | None,
    user: User | None,
) -> None:
    from app.models.year_end_closing import YearEndReconciliation

    assert_editable(closing)
    if not (1900 <= account_number <= 1999 or account_number == TAX_ACCOUNT):
        raise ClosingError("Bara kassa-, bank- och skattekonton stäms av här")
    record = next((r for r in closing.reconciliations if r.account_number == account_number), None)
    if record is None:
        record = YearEndReconciliation(closing_id=closing.id, account_number=account_number)
        db.add(record)
        closing.reconciliations.append(record)
    record.statement_balance = statement_balance
    record.note = note
    record.updated_by = user_label(user)
    record.updated_at = datetime.utcnow()
    db.flush()


CHECKLIST = [
    ("purchases_booked", "Alla kvitton och leverantörsfakturor för {label} är bokförda", None, None),
    ("sales_invoiced", "Allt som levererats under {label} är fakturerat", None, None),
    ("payroll_booked", "Lön och arbetsgivaravgifter för {month} är bokförda", None, None),
    ("inventory_counted", "Varulagret är inventerat per {end}", "Har du inget lager markerar du Ej tillämpligt.", None),
    (
        "contracts_reviewed",
        "Avtal som löper över årsskiftet är genomgångna",
        "Hyror, abonnemang och förskott. De periodiseras i nästa steg.",
        None,
    ),
    ("assets_checked", "Inventarierna finns kvar och stämmer med anläggningsregistret", None, "/fixed-assets"),
    (
        "impairment_reviewed",
        "Ingen tillgång har tappat så mycket i värde att den ska skrivas ned",
        "Till exempel en maskin som är skadad eller inte används längre. Är värdefallet bestående bokför du det i steg 2 "
        "med Annan justering: debet 7730, kredit 1228. Har du inga tillgångar markerar du Ej tillämpligt.",
        "/fixed-assets",
    ),
    (
        "doubtful_receivables",
        "Osäkra kundfordringar är bedömda",
        "Tror du inte att en kund kommer att betala ska fordran skrivas ned. Har du inga obetalda fakturor markerar du "
        "Ej tillämpligt.",
        "/invoices",
    ),
]
CHECKLIST_STATUSES = ("open", "done", "not_applicable")


def checklist(fiscal_year: FiscalYear, closing: YearEndClosing | None) -> list[dict]:
    saved = {i.key: i for i in (closing.checklist_items if closing else [])}
    out = []
    for key, title, hint, link in CHECKLIST:
        item = saved.get(key)
        out.append(
            {
                "key": key,
                "title": title.format(
                    label=fiscal_year.label,
                    month=_month_name(fiscal_year.end_date),
                    end=long_date(fiscal_year.end_date),
                ),
                "hint": hint,
                "link": link,
                "status": item.status if item else "open",
                "note": item.note if item else None,
                "updated_by": item.updated_by if item else None,
            }
        )
    return out


def set_checklist_item(
    db: Session, closing: YearEndClosing, key: str, status: str, note: str | None, user: User | None
) -> None:
    from app.models.year_end_closing import YearEndChecklistItem

    assert_editable(closing)
    if key not in {k for k, *_ in CHECKLIST}:
        raise ClosingError(f"Okänd punkt i checklistan: {key}")
    if status not in CHECKLIST_STATUSES:
        raise ClosingError(f"Okänd status: {status}")
    item = next((i for i in closing.checklist_items if i.key == key), None)
    if item is None:
        item = YearEndChecklistItem(closing_id=closing.id, key=key)
        db.add(item)
        closing.checklist_items.append(item)
    item.status = status
    item.note = note
    item.updated_by = user_label(user)
    item.updated_at = datetime.utcnow()
    db.flush()


# ---------------------------------------------------------------------------
# the cash method: invoices open at the end of the year
# ---------------------------------------------------------------------------


def _default_number(db: Session, company_id: int, fiscal_year_id: int, kind: str, fallback: int) -> int:
    from app.services import default_account_service

    account = default_account_service.get_default_account(db, company_id, fiscal_year_id, kind)
    return account.account_number if account else fallback


def _account_number(db: Session, account_id: int | None) -> int | None:
    if account_id is None:
        return None
    account = db.query(Account).filter(Account.id == account_id).first()
    return account.account_number if account else None


def cutoff_candidates(db: Session, company: Company, fiscal_year: FiscalYear) -> list[dict]:
    """Invoices that were not fully paid at the end of the year and are not booked
    yet. With the cash method they must still be booked on the year."""
    from app.models.invoice import (
        Invoice,
        InvoicePayment,
        InvoiceStatus,
        SupplierInvoice,
        SupplierInvoicePayment,
    )

    if company.accounting_basis != AccountingBasis.CASH:
        return []
    end = fiscal_year.end_date
    out = []
    invoices = (
        db.query(Invoice)
        .filter(
            Invoice.company_id == company.id,
            Invoice.status == InvoiceStatus.ISSUED,
            Invoice.invoice_date <= end,
            Invoice.invoice_verification_id.is_(None),
        )
        .order_by(Invoice.invoice_date, Invoice.invoice_number)
        .all()
    )
    for inv in invoices:
        payments = db.query(InvoicePayment).filter(InvoicePayment.invoice_id == inv.id).all()
        paid = sum((_d(p.amount) for p in payments if p.payment_date <= end), ZERO)
        open_amount = _d(inv.total_amount) - paid
        if open_amount <= 0:
            continue
        later = [p for p in payments if p.payment_date > end and p.verification_id is not None]
        out.append(
            {
                "kind": "customer",
                "id": inv.id,
                "label": f"Kundfaktura {inv.invoice_series}{inv.invoice_number}",
                "invoice_date": inv.invoice_date,
                "total_amount": _d(inv.total_amount),
                "vat_amount": _d(inv.vat_amount),
                "open_amount": open_amount,
                "open_vat": _kr_ore(_d(inv.vat_amount) * open_amount / _d(inv.total_amount)),
                "later_payments": [{"date": p.payment_date, "amount": _d(p.amount)} for p in later],
            }
        )
    supplier_invoices = (
        db.query(SupplierInvoice)
        .filter(
            SupplierInvoice.company_id == company.id,
            SupplierInvoice.status == InvoiceStatus.ISSUED,
            SupplierInvoice.invoice_date <= end,
            SupplierInvoice.invoice_verification_id.is_(None),
        )
        .order_by(SupplierInvoice.invoice_date, SupplierInvoice.id)
        .all()
    )
    for inv in supplier_invoices:
        payments = db.query(SupplierInvoicePayment).filter(SupplierInvoicePayment.supplier_invoice_id == inv.id).all()
        paid = sum((_d(p.amount) for p in payments if p.payment_date <= end), ZERO)
        open_amount = _d(inv.total_amount) - paid
        if open_amount <= 0:
            continue
        later = [p for p in payments if p.payment_date > end and p.verification_id is not None]
        out.append(
            {
                "kind": "supplier",
                "id": inv.id,
                "label": f"Leverantörsfaktura {inv.supplier_invoice_number}",
                "invoice_date": inv.invoice_date,
                "total_amount": _d(inv.total_amount),
                "vat_amount": _d(inv.vat_amount),
                "open_amount": open_amount,
                "open_vat": (
                    _kr_ore(_d(inv.vat_amount) * open_amount / _d(inv.total_amount))
                    if company.is_vat_registered
                    else ZERO
                ),
                "later_payments": [{"date": p.payment_date, "amount": _d(p.amount)} for p in later],
            }
        )
    return out


def _kr_ore(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _deducted_input_vat(db: Session, verification_id: int) -> bool:
    from app.models.verification import TransactionLine

    return (
        db.query(TransactionLine.id)
        .join(Account, Account.id == TransactionLine.account_id)
        .filter(TransactionLine.verification_id == verification_id, Account.account_number.between(2640, 2649))
        .first()
        is not None
    )


def _invoice_lines(
    db: Session, company: Company, fiscal_year: FiscalYear, inv, ratio: Decimal, customer: bool, vat_is_cost: bool
):
    """Revenue/cost lines and VAT lines for a share (ratio) of an invoice, by account number.

    ``vat_is_cost``: the VAT on a supplier invoice belongs to the cost, for a company that may not deduct it."""
    from app.models.default_account import DefaultAccountType
    from app.services import default_account_service

    net_by_account: dict[int, Decimal] = defaultdict(lambda: ZERO)
    vat_by_account: dict[int, Decimal] = defaultdict(lambda: ZERO)
    lines = inv.invoice_lines if customer else inv.supplier_invoice_lines
    eu = not customer and not vat_is_cost and reverse_charge.is_eu(inv.vat_type)
    purchases = []
    for line in lines:
        number = _account_number(db, line.account_id)
        if number is None and eu:
            number = reverse_charge.purchase_account(inv.vat_type, line.vat_rate)
        if number is None:
            if customer:
                account = default_account_service.get_revenue_account_for_vat_rate(
                    db, company.id, fiscal_year.id, line.vat_rate
                )
                number = account.account_number if account else 3001
            else:
                number = _default_number(db, company.id, fiscal_year.id, DefaultAccountType.EXPENSE_DEFAULT, 6570)
        net_by_account[number] += _kr_ore(_d(line.net_amount) * ratio)
        purchases.append((number, _kr_ore(_d(line.net_amount) * ratio), line.vat_rate))
        vat = _kr_ore(_d(line.vat_amount) * ratio)
        if vat and vat_is_cost and not customer:
            net_by_account[number] += vat
        elif vat:
            if customer:
                account = default_account_service.get_vat_outgoing_account_for_rate(
                    db, company.id, fiscal_year.id, Decimal(str(float(line.vat_rate)))
                )
                vat_number = account.account_number if account else 2611
            else:
                vat_number = _default_number(db, company.id, fiscal_year.id, DefaultAccountType.VAT_INCOMING_25, 2640)
            vat_by_account[vat_number] += vat
    if eu:
        # all of it adds up to zero, so it can go with the VAT lines
        for number, amount in reverse_charge.postings(inv.vat_type, purchases):
            vat_by_account[number] += amount
    return net_by_account, vat_by_account


def book_cutoff(
    db: Session,
    company: Company,
    fiscal_year: FiscalYear,
    closing: YearEndClosing,
    user: User | None,
    after_declaration: bool = False,
) -> list[Verification]:
    """Book every invoice that was open at the end of the year (cash method), one
    verification each on the last day of the year. A payment of such an invoice
    that is already booked as income or cost next year is corrected so that it
    clears the receivable or payable instead.

    ``after_declaration``: the last VAT period is already declared and locked. The VAT
    still belongs to it, so the user has said that they will correct that declaration."""
    from app.models.default_account import DefaultAccountType
    from app.models.invoice import Invoice, InvoicePayment, SupplierInvoice, SupplierInvoicePayment

    lock_for_booking(db, closing)
    assert_editable(closing)
    candidates = cutoff_candidates(db, company, fiscal_year)
    if not candidates:
        raise ClosingError("Det finns inga obetalda fakturor att bokföra")
    series = closing_series(db, closing)
    receivable = _default_number(db, company.id, fiscal_year.id, DefaultAccountType.ACCOUNTS_RECEIVABLE, 1510)
    payable = _default_number(db, company.id, fiscal_year.id, DefaultAccountType.ACCOUNTS_PAYABLE, 2440)
    booked: list[Verification] = []
    try:
        for c in candidates:
            customer = c["kind"] == "customer"
            inv = db.get(Invoice if customer else SupplierInvoice, c["id"])
            ratio = c["open_amount"] / c["total_amount"]
            vat_is_cost = not company.is_vat_registered
            nets, vats = _invoice_lines(db, company, fiscal_year, inv, ratio, customer, vat_is_cost)
            lines = _cutoff_lines(nets, vats, c["open_amount"], receivable if customer else payable, customer)
            verification = ledger_service.post_verification(
                db,
                company_id=company.id,
                fiscal_year=fiscal_year,
                series=series,
                transaction_date=fiscal_year.end_date,
                description=f"{c['label']}, obetald {long_date(fiscal_year.end_date)}",
                lines=lines,
                year_end=after_declaration or not any(vats.values()),
            )
            inv.invoice_verification_id = verification.id
            booked.append(verification)

            # payments after the year end already booked with the cash method
            payment_model = InvoicePayment if customer else SupplierInvoicePayment
            parent = payment_model.invoice_id if customer else payment_model.supplier_invoice_id
            for payment in db.query(payment_model).filter(
                parent == inv.id, payment_model.payment_date > fiscal_year.end_date
            ):
                if payment.verification_id is None:
                    continue
                # in a declared period: corrected on the first day that is open
                corrected_on = ledger_service.first_open_day(db, company.id, payment.payment_date)
                pay_year = fixed_asset_service.fiscal_year_for_date(db, company.id, corrected_on)
                if pay_year is None:
                    raise ClosingError(
                        f"Betalningen av {c['label']} behöver rättas {corrected_on.isoformat()}, men inget räkenskapsår "
                        "omfattar det datumet. Lägg upp året först."
                    )
                share = _d(payment.amount) / c["total_amount"]
                # the correction reverses the payment as it was booked, also if VAT was deducted by mistake
                payment_vat_is_cost = vat_is_cost and not _deducted_input_vat(db, payment.verification_id)
                p_nets, p_vats = _invoice_lines(db, company, pay_year, inv, share, customer, payment_vat_is_cost)
                correction = [
                    PostingLine(line.account_number, debit=line.credit, credit=line.debit)
                    for line in _cutoff_lines(
                        p_nets, p_vats, _d(payment.amount), receivable if customer else payable, customer
                    )
                ]
                fix = ledger_service.post_verification(
                    db,
                    company_id=company.id,
                    fiscal_year=pay_year,
                    series="A",
                    transaction_date=corrected_on,
                    description=f"Rättelse av betalning, {c['label']}: fordran/skuld bokförd i bokslutet {fiscal_year.label}",
                    lines=correction,
                )
                booked.append(fix)
    except ledger_service.PeriodLockedError as e:
        raise ClosingError(
            f"{e} Med kontantmetoden ska obetalda fakturor bokföras på det gamla året innan momsdeklarationen för "
            "årets sista period lämnas, eftersom momsen hör till den perioden. Är den redan lämnad kan du bokföra dem "
            "ändå och sedan lämna en rättad momsdeklaration för perioden."
        ) from e
    _remember(closing, "cutoff_verification_ids", [v.id for v in booked])
    add_event(
        db,
        closing,
        "cash_cutoff",
        user,
        details={"verifications": [v.id for v in booked], "after_declaration": after_declaration},
    )
    return booked


def _cutoff_lines(
    nets: dict[int, Decimal], vats: dict[int, Decimal], amount: Decimal, ledger_account: int, customer: bool
) -> list[PostingLine]:
    """Customer: D receivable / K revenue / K VAT. Supplier: D cost / D VAT / K payable.
    The öre left by rounding goes to the largest revenue or cost line."""
    rounding = amount - sum(nets.values(), ZERO) - sum(vats.values(), ZERO)
    if rounding and nets:
        largest = max(nets, key=lambda n: nets[n])
        nets[largest] += rounding
    if customer:
        lines = [PostingLine(ledger_account, debit=amount)]
        lines += [PostingLine(n, credit=v) for n, v in sorted(nets.items())]
        lines += [PostingLine(n, credit=v) for n, v in sorted(vats.items())]
    else:
        lines = [PostingLine(n, debit=v) for n, v in sorted(nets.items())]
        lines += [PostingLine.signed(n, v) for n, v in sorted(vats.items())]
        lines.append(PostingLine(ledger_account, credit=amount))
    return lines


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------


@dataclass
class Check:
    code: str
    severity: str  # ok | warning | blocking
    title: str
    detail: str
    action: dict | None = None
    acknowledged: dict | None = None

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "action": self.action,
            "acknowledged": self.acknowledged,
        }


def _kr_text(amount: Decimal) -> str:
    value = _kr(_d(amount))
    sign = "−" if value < 0 else ""
    return f"{sign}{abs(value):,.0f}".replace(",", " ") + " kr"


def _period_text(fiscal_year: FiscalYear) -> str:
    s, e = fiscal_year.start_date, fiscal_year.end_date
    if s.year == e.year:
        return f"{s.day} {_month_name(s)} – {e.day} {_month_name(e)} {e.year}"
    return f"{long_date(s)} – {long_date(e)}"


def _open_customer_invoices(db: Session, company_id: int, end: date) -> Decimal:
    from app.models.invoice import Invoice, InvoicePayment, InvoiceStatus

    total = ZERO
    for inv in db.query(Invoice).filter(
        Invoice.company_id == company_id, Invoice.status == InvoiceStatus.ISSUED, Invoice.invoice_date <= end
    ):
        paid = sum(
            (
                _d(p.amount)
                for p in db.query(InvoicePayment).filter(InvoicePayment.invoice_id == inv.id)
                if p.payment_date <= end
            ),
            ZERO,
        )
        total += max(_d(inv.total_amount) - paid, ZERO)
    return total


def _open_supplier_invoices(db: Session, company_id: int, end: date) -> Decimal:
    from app.models.invoice import InvoiceStatus, SupplierInvoice, SupplierInvoicePayment

    total = ZERO
    for inv in db.query(SupplierInvoice).filter(
        SupplierInvoice.company_id == company_id,
        SupplierInvoice.status == InvoiceStatus.ISSUED,
        SupplierInvoice.invoice_date <= end,
    ):
        paid = sum(
            (
                _d(p.amount)
                for p in db.query(SupplierInvoicePayment).filter(SupplierInvoicePayment.supplier_invoice_id == inv.id)
                if p.payment_date <= end
            ),
            ZERO,
        )
        total += max(_d(inv.total_amount) - paid, ZERO)
    return total


def _drafts(db: Session, company_id: int, fiscal_year: FiscalYear) -> int:
    from app.models.expense import Expense, ExpenseStatus
    from app.models.invoice import Invoice, InvoiceStatus, SupplierInvoice

    start, end = fiscal_year.start_date, fiscal_year.end_date
    count = (
        db.query(Invoice)
        .filter(
            Invoice.company_id == company_id,
            Invoice.status == InvoiceStatus.DRAFT,
            Invoice.invoice_date.between(start, end),
        )
        .count()
    )
    count += (
        db.query(SupplierInvoice)
        .filter(
            SupplierInvoice.company_id == company_id,
            SupplierInvoice.status == InvoiceStatus.DRAFT,
            SupplierInvoice.invoice_date.between(start, end),
        )
        .count()
    )
    count += (
        db.query(Expense)
        .filter(
            Expense.company_id == company_id,
            Expense.status.in_([ExpenseStatus.DRAFT, ExpenseStatus.SUBMITTED, ExpenseStatus.APPROVED]),
            Expense.verification_id.is_(None),
            Expense.expense_date.between(start, end),
        )
        .count()
    )
    return count


def _unbalanced(db: Session, company_id: int, fiscal_year_id: int) -> list[tuple[str, Decimal]]:
    """Verifications where debit and credit differ, with the difference."""
    from sqlalchemy import func

    from app.models.verification import TransactionLine

    rows = (
        db.query(
            Verification.series,
            Verification.verification_number,
            func.sum(TransactionLine.debit) - func.sum(TransactionLine.credit),
        )
        .join(TransactionLine, TransactionLine.verification_id == Verification.id)
        .filter(Verification.company_id == company_id, Verification.fiscal_year_id == fiscal_year_id)
        .group_by(Verification.id, Verification.series, Verification.verification_number)
        .having(func.sum(TransactionLine.debit) != func.sum(TransactionLine.credit))
        .all()
    )
    found = [(f"{s}{n}", _kr_ore(_d(difference))) for s, n, difference in rows]
    return [(label, difference) for label, difference in found if difference]


def _series_summary(db: Session, company_id: int, fiscal_year_id: int) -> tuple[str, int]:
    from sqlalchemy import func

    rows = (
        db.query(
            Verification.series, func.min(Verification.verification_number), func.max(Verification.verification_number)
        )
        .filter(Verification.company_id == company_id, Verification.fiscal_year_id == fiscal_year_id)
        .group_by(Verification.series)
        .order_by(Verification.series)
        .all()
    )
    count = db.query(Verification).filter(Verification.fiscal_year_id == fiscal_year_id).count()
    if not rows:
        return "Inga verifikationer", 0
    return ", ".join(f"{s}{lo}–{s}{hi}" if lo != hi else f"{s}{lo}" for s, lo, hi in rows), count


def run_checks(
    db: Session,
    company: Company,
    fiscal_year: FiscalYear,
    closing: YearEndClosing | None,
    today: date | None = None,
) -> list[Check]:
    today = today or date.today()
    checks: list[Check] = []
    profile = company_forms.get_profile(company)
    balances = fiscal_year_service.closing_balances(db, fiscal_year)
    end = fiscal_year.end_date
    acks = acknowledgements(closing) if closing else {}

    def add(check: Check) -> None:
        ack = acks.get(check.code)
        if check.severity == "warning" and ack and ack.get("detail") in (None, check.detail):
            check.acknowledged = ack
        checks.append(check)

    # the year has ended
    if today > end:
        add(Check("year_ended", "ok", "Räkenskapsåret är slut", f"{_period_text(fiscal_year)}."))
    else:
        add(
            Check(
                "year_ended",
                "blocking",
                "Räkenskapsåret är inte slut",
                f"Bokslutet kan slutföras efter {long_date(end)}. Du kan förbereda stegen redan nu.",
            )
        )

    # company form
    if profile is None:
        suggestion = company_forms.suggest_company_form(company.org_number)
        hint = (
            f" Organisationsnumret tyder på {company_forms.profile_for(suggestion).label.lower()}."
            if suggestion
            else ""
        )
        add(
            Check(
                "company_form",
                "blocking",
                "Bolagsform saknas",
                "Välj aktiebolag eller enskild firma under Företagsinställningar. Den styr hur bokslutet görs." + hint,
                {"type": "link", "label": "Öppna Företagsinställningar", "to": "/settings"},
            )
        )
    else:
        add(
            Check(
                "company_form",
                "ok",
                f"Bolagsform: {profile.label.lower()}",
                f"Styr skatt, konton och deklaration ({profile.tax_return}).",
            )
        )
        if profile.requires_calendar_year and not (
            fiscal_year.start_date.month == 1 and fiscal_year.start_date.day == 1 and end.month == 12 and end.day == 31
        ):
            add(
                Check(
                    "calendar_year",
                    "blocking",
                    "En enskild firma ska ha kalenderår som räkenskapsår",
                    f"Räkenskapsåret {fiscal_year.label} är {_period_text(fiscal_year)}. Bokföringslagen kräver kalenderår "
                    "för enskilda näringsidkare.",
                )
            )

    # previous year closed and opening balances
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    if previous is None:
        add(
            Check(
                "previous_year", "ok", "Första räkenskapsåret i Reknir", "Det finns inget tidigare år att stämma mot."
            )
        )
    elif not previous.is_closed:
        add(
            Check(
                "previous_year",
                "blocking",
                f"Föregående år ({previous.label}) är inte stängt",
                f"Gör bokslutet för {previous.label} först. Gjordes det i ett annat program markerar du året som stängt.",
                {
                    "type": "mark_closed",
                    "label": f"Markera {previous.label} som stängt",
                    "fiscal_year_id": previous.id,
                },
            )
        )
    else:
        prev_closing = get_closing(db, previous)
        if prev_closing and prev_closing.status == ClosingStatus.COMPLETED and prev_closing.completed_at:
            detail = f"Bokslutet för {previous.label} slutfördes {long_date(prev_closing.completed_at.date())}."
        elif prev_closing and prev_closing.status == ClosingStatus.CLOSED_ELSEWHERE:
            detail = f"{previous.label} är markerat som stängt i ett annat program."
        else:
            detail = f"{previous.label} är stängt."
        add(Check("previous_year", "ok", "Föregående år är stängt", detail))
    if previous is not None:
        differences = fiscal_year_service.opening_balance_differences(db, previous, fiscal_year)
        if differences:
            listed = ", ".join(
                f"{d['account_number']} ({_kr_text(d['opening_balance'])} i stället för {_kr_text(d['expected'])})"
                for d in differences[:3]
            )
            more = f" och {len(differences) - 3} till" if len(differences) > 3 else ""
            problem = fiscal_year_service.carry_problem(db, previous)
            add(
                Check(
                    "opening_balances",
                    "blocking",
                    "Ingående balanser stämmer inte med föregående års utgående",
                    f"{listed}{more}. "
                    + (problem or "Ingående balans ska vara samma som föregående års utgående balans."),
                    None if problem else {"type": "carry_opening_balances", "label": "Uppdatera ingående balanser"},
                )
            )
        else:
            add(
                Check(
                    "opening_balances",
                    "ok",
                    "Ingående balanser stämmer",
                    f"IB {fiscal_year.label} är lika med UB {previous.label} på alla balanskonton.",
                )
            )

    # numbering and balance
    gaps = [g for g in ledger_service.find_gaps(db, company.id, fiscal_year.id) if not g["explanation"]]
    if gaps:
        listed = ", ".join(f"{g['series']}{g['verification_number']}" for g in gaps[:5])
        more = f" och {len(gaps) - 5} till" if len(gaps) > 5 else ""
        add(
            Check(
                "gaps",
                "blocking",
                "Luckor i verifikationsnumreringen",
                f"Nummer saknas: {listed}{more}. Förklara varför de saknas innan bokslutet.",
                {"type": "link", "label": "Förklara luckorna på översikten", "to": "/"},
            )
        )
    else:
        series_text, count = _series_summary(db, company.id, fiscal_year.id)
        add(Check("gaps", "ok", "Obruten nummerserie", f"Verifikationer {series_text}, inga luckor."))
    unbalanced = _unbalanced(db, company.id, fiscal_year.id)
    labels = ", ".join(label for label, _ in unbalanced[:5])
    if len(unbalanced) > 5:
        labels += f" och {len(unbalanced) - 5} till"
    total_off = sum((difference for _, difference in unbalanced), ZERO)
    total_text = f"{abs(total_off):.2f}".replace(".", ",") + " kr"
    if unbalanced and abs(total_off) < 1 and all(abs(difference) < 1 for _, difference in unbalanced):
        # Invoices booked by earlier versions could be some öre off, and a posted
        # verification cannot be changed
        add(
            Check(
                "unbalanced",
                "warning",
                "Öresdifferenser i verifikationer",
                f"Debet och kredit skiljer sig med mindre än en krona i {labels}, sammanlagt "
                f"{total_text}. Det kommer från avrundning av fakturarader. Kvittera om du har kontrollerat dem.",
                {"type": "link", "label": "Visa verifikationer", "to": "/verifications"},
            )
        )
    elif unbalanced:
        add(
            Check(
                "unbalanced",
                "blocking",
                "Verifikationer som inte balanserar",
                f"Debet och kredit skiljer sig i {labels}, sammanlagt {total_text}. Rätta dem med en ändringsverifikation.",
                {"type": "link", "label": "Visa verifikationer", "to": "/verifications"},
            )
        )
    else:
        _, count = _series_summary(db, company.id, fiscal_year.id)
        add(
            Check(
                "unbalanced",
                "ok",
                "Alla verifikationer balanserar",
                f"Debet är lika med kredit i alla {count} verifikationer.",
            )
        )

    # manual closing entries
    if balances.get(8999):
        add(
            Check(
                "manual_result",
                "blocking",
                "Årets resultat är redan bokfört",
                "Konto 8999 har redan en bokning. Bokslutet bokför årets resultat själv: rätta den manuella "
                "verifikationen först.",
            )
        )
    # last year's result still on 2099; a result booked by hand this year is on 8999 too
    if profile is not None and profile.has_profit_appropriation:
        left_over = balances.get(profile.result_account, ZERO) + balances.get(8999, ZERO)
        if left_over:
            result_account, target = profile.result_account, profile.carried_result_account
            debit, credit = (result_account, target) if left_over < 0 else (target, result_account)
            add(
                Check(
                    "previous_result_on_2099",
                    "blocking",
                    "Förra årets resultat ligger kvar på 2099",
                    f"Det blandas annars ihop med resultatet för {fiscal_year.label}. Bokför en verifikation i "
                    f"{fiscal_year.label}: debet {debit}, kredit {credit}, {_kr_text(abs(left_over))}.",
                    {"type": "link", "label": "Öppna verifikationer", "to": "/verifications"},
                )
            )
    booked_tax = _sum_range(balances, 8900, 8989)
    if booked_tax and profile is not None:
        if profile.books_income_tax:
            add(
                Check(
                    "manual_tax",
                    "warning",
                    "Skatt är redan bokförd",
                    f"Det finns {_kr_text(booked_tax)} på 89xx. Bokslutet bokför bara skillnaden mot den beräknade skatten.",
                )
            )
        else:
            add(
                Check(
                    "manual_tax",
                    "blocking",
                    "Skatt är bokförd i en enskild firma",
                    f"Det finns {_kr_text(booked_tax)} på 89xx. En enskild firma bokför ingen inkomstskatt: egna skatter "
                    "bokförs som uttag (2012/2013). Rätta bokföringen först, annars blir resultatet i NE-bilagan för lågt.",
                )
            )
    fund_accounts = [n for n in range(8810, 8820) if balances.get(n)]
    if fund_accounts and profile is not None and not profile.periodiseringsfond_in_books:
        add(
            Check(
                "manual_fund",
                "blocking",
                "Periodiseringsfond är bokförd i en enskild firma",
                f"Det finns belopp på {', '.join(map(str, fund_accounts))}. En enskild firma gör avsättning och återföring "
                "bara i NE-bilagan. Rätta bokföringen först, annars räknas fonden två gånger.",
            )
        )

    # what the tax return needs but Reknir does not do
    if profile is not None:
        opening = {n: _d(a.opening_balance) for n, a in _accounts_by_number(db, fiscal_year).items()}
        for item in tax_accounts.unsupported(profile.tax_return, opening, balances):
            add(
                Check(
                    f"unsupported_{item['code']}",
                    "warning",
                    item["title"],
                    f"Konto {', '.join(map(str, item['accounts']))}. {item['detail']}",
                )
            )

    # ledgers against the accounts (accrual basis)
    if company.accounting_basis == AccountingBasis.ACCRUAL:
        open_ar = _open_customer_invoices(db, company.id, end)
        ar = balances.get(1510, ZERO)
        if open_ar != ar:
            add(
                Check(
                    "receivables",
                    "warning",
                    "Kundreskontran stämmer inte med konto 1510 Kundfordringar",
                    f"Obetalda kundfakturor: {_kr_text(open_ar)}. Saldo på 1510: {_kr_text(ar)}. Differensen på "
                    f"{_kr_text(abs(open_ar - ar))} beror ofta på en inbetalning som bokförts direkt i en verifikation "
                    "utan att fakturan markerats som betald.",
                    {"type": "link", "label": "Visa obetalda fakturor", "to": "/invoices"},
                )
            )
        else:
            add(
                Check(
                    "receivables",
                    "ok",
                    "Kundreskontran stämmer",
                    f"Obetalda kundfakturor {_kr_text(open_ar)} = saldo på 1510.",
                )
            )
        open_ap = _open_supplier_invoices(db, company.id, end)
        ap = -balances.get(2440, ZERO)
        if open_ap != ap:
            add(
                Check(
                    "payables",
                    "warning",
                    "Leverantörsreskontran stämmer inte med konto 2440 Leverantörsskulder",
                    f"Obetalda leverantörsfakturor: {_kr_text(open_ap)}. Saldo på 2440: {_kr_text(ap)}.",
                    {"type": "link", "label": "Visa leverantörsfakturor", "to": "/invoices"},
                )
            )
        else:
            add(
                Check(
                    "payables",
                    "ok",
                    "Leverantörsreskontran stämmer",
                    f"Obetalda leverantörsfakturor {_kr_text(open_ap)} = saldo på 2440.",
                )
            )
    else:
        candidates = cutoff_candidates(db, company, fiscal_year)
        if candidates:
            add(
                Check(
                    "cash_cutoff",
                    "blocking",
                    "Obetalda fakturor vid årsskiftet är inte bokförda",
                    f"{len(candidates)} fakturor var obetalda {long_date(end)}. Med kontantmetoden ska de ändå bokföras på "
                    f"{fiscal_year.label}, före momsdeklarationen för årets sista period.",
                    {"type": "cash_cutoff", "label": "Bokför obetalda fakturor"},
                )
            )
        else:
            done = closing.get_list("cutoff_verification_ids") if closing else []
            detail = (
                f"{len(done)} verifikationer bokförda i bokslutet."
                if done
                else "Inga fakturor var obetalda vid årsskiftet."
            )
            add(Check("cash_cutoff", "ok", "Obetalda fakturor vid årsskiftet är bokförda", detail))

    # VAT
    if company.is_vat_registered:
        vat_accounts = {n: v for n, v in balances.items() if 2610 <= n <= 2649 and v}
        if vat_accounts:
            listed = ", ".join(f"{n} ({_kr_text(-v if n < 2640 else v)})" for n, v in sorted(vat_accounts.items())[:4])
            add(
                Check(
                    "vat",
                    "warning",
                    "Momsen för årets sista period är inte redovisad",
                    f"Det finns saldo på momskontona: {listed}. Gör momsredovisningen så att momsen förs till 2650 "
                    "innan bokslutet, eller kvittera om den görs senare.",
                    {"type": "link", "label": "Öppna momsrapporten", "to": "/reports"},
                )
            )
        else:
            through = ledger_service.locked_through(db, company.id)
            detail = (
                f"Perioden till och med {long_date(end)} är låst. Bokslutets poster rör inte momsen och får bokföras ändå."
                if through and through >= end
                else "Momskontona är avräknade."
            )
            add(Check("vat", "ok", "Momsen är redovisad för hela året", detail))

    # drafts
    drafts = _drafts(db, company.id, fiscal_year)
    if drafts:
        add(
            Check(
                "drafts",
                "warning",
                "Det finns utkast som inte är bokförda",
                f"{drafts} fakturor eller utlägg med datum i {fiscal_year.label} är inte bokförda. Bokför dem eller ta "
                "bort dem om de inte ska med.",
                {"type": "link", "label": "Visa fakturor", "to": "/invoices"},
            )
        )

    # cash cannot be negative
    if balances.get(1910, ZERO) < 0:
        add(
            Check(
                "negative_cash",
                "warning",
                "Kassan är negativ",
                f"1910 Kassa har saldot {_kr_text(balances[1910])}. En kassa kan inte vara negativ, så oftast saknas en "
                "insättning eller ett uttag.",
            )
        )

    # last year's result still on 2098
    if profile is not None and profile.has_profit_appropriation and balances.get(2098):
        add(
            Check(
                "previous_result",
                "warning",
                "Föregående års resultat är inte disponerat",
                f"Konto 2098 har {_kr_text(-balances[2098])} kvar. Bokför årsstämmans beslut om förra årets resultat "
                "(vinstdispositionen) i förra årets bokslut.",
            )
        )

    # a stock on an account the stock adjustment does not book on
    other_stock = {n: v for n, v in balances.items() if 1400 <= n <= 1469 and n not in STOCK_ACCOUNTS and v}
    if other_stock:
        listed = ", ".join(f"{n} ({_kr_text(v)})" for n, v in sorted(other_stock.items()))
        add(
            Check(
                "stock_accounts",
                "warning",
                "Varulager på ett konto som bokslutet inte räknar med",
                f"Det finns saldo på {listed}. Justeringen Varulager i steg 2 bokförs på "
                f"{', '.join(map(str, STOCK_ACCOUNTS))}, så lagret kan räknas två gånger. Flytta saldot till det konto "
                "som passar, oftast 1460, innan du anger lagrets värde.",
                {"type": "link", "label": "Öppna verifikationer", "to": "/verifications"},
            )
        )

    # employees, but no semesterlöneskuld in the closing or booked by hand
    wages = _sum_range(balances, 7000, 7089) + _sum_range(balances, 7100, 7289)
    vacation_debt = -balances.get(2920, ZERO)
    has_adjustment = closing is not None and any(a.kind == "vacation_pay" for a in closing.adjustments)
    change_booked = any(v for n, v in balances.items() if 7090 <= n <= 7099 or 7290 <= n <= 7299)
    if (wages > 0 or vacation_debt) and not has_adjustment and not change_booked:
        found = (
            f"Det finns löner på {_kr_text(wages)} i {fiscal_year.label}."
            if wages > 0
            else f"Konto 2920 har {_kr_text(vacation_debt)} från tidigare år."
        )
        add(
            Check(
                "missing_vacation_pay",
                "warning",
                "Semesterlöneskulden är inte uppdaterad",
                f"{found} Semester som är intjänad men inte uttagen vid årets slut är en skuld. Lägg till den i steg 2 "
                "under Semesterlöneskuld, så försvinner varningen. Finns ingen sparad semester kvitterar du den i stället.",
            )
        )

    # assets that are depreciated but that the register cannot hold
    with_adjustments = _apply(
        balances,
        [PostingLine(a.debit_account, debit=_d(a.amount)) for a in (closing.adjustments if closing else [])],
    )
    for item in fixed_asset_service.outside_register(with_adjustments):
        listed = ", ".join(map(str, item["accounts"]))
        add(
            Check(
                f"outside_register_{item['accumulated_account']}",
                "warning",
                f"Ingen avskrivning på {item['what']}",
                f"Konto {listed} har {_kr_text(item['book_value'])} kvar, och ingen avskrivning är bokförd i "
                f"{fiscal_year.label}. Anläggningsregistret räknar inte på {item['what']}. Bokför årets avskrivning i "
                f"steg 2 med Annan justering: debet {item['expense_account']}, kredit {item['accumulated_account']}. Då "
                "försvinner varningen.",
            )
        )

    # asset register
    reconciliation = fixed_asset_service.reconcile(db, company.id, fiscal_year)
    if reconciliation:
        differing = [r for r in reconciliation if r["difference"]]
        if differing:
            listed = "; ".join(
                f"{r['account_number']}: bokföringen {_kr_text(r['ledger'])}, registret {_kr_text(r['register'])}"
                for r in differing[:3]
            )
            add(
                Check(
                    "asset_register",
                    "warning",
                    "Anläggningsregistret stämmer inte med bokföringen",
                    f"{listed}. Lägg till tillgångar som saknas i registret innan bokslutet.",
                    {"type": "link", "label": "Öppna anläggningsregistret", "to": "/fixed-assets"},
                )
            )
        else:
            add(
                Check(
                    "asset_register",
                    "ok",
                    "Anläggningsregistret stämmer med bokföringen",
                    "12xx-kontona har samma värden som registret.",
                )
            )

    # balances against bank statements and the tax account
    rows = reconciliation_rows(db, fiscal_year, closing, balances)
    for row in rows:
        if row["status"] != "differs":
            continue
        if row["kind"] == "tax_account":
            add(
                Check(
                    "tax_account",
                    "warning",
                    "Skattekontot stämmer inte",
                    f"Bokfört {_kr_text(row['ledger_balance'])}, enligt skattekontot {_kr_text(row['statement_balance'])}. "
                    "Ofta saknas ränta eller en debitering som bokförs i januari.",
                )
            )
        else:
            add(
                Check(
                    f"bank_{row['account_number']}",
                    "blocking",
                    f"Saldot på {row['account_number']} {row['name']} stämmer inte",
                    f"Bokfört {_kr_text(row['ledger_balance'])}, enligt {row['source'].lower()} "
                    f"{_kr_text(row['statement_balance'])}: differens {_kr_text(row['difference'])}.",
                )
            )
    for row in rows:
        if row["kind"] != "tax_account" and row["status"] == "missing":
            what = "kassans saldo enligt kassaräkningen" if row["kind"] == "cash" else "saldot enligt kontoutdraget"
            add(
                Check(
                    f"bank_{row['account_number']}",
                    "blocking",
                    f"{row['account_number']} {row['name']} är inte avstämt",
                    f"Skriv in {what} per {long_date(end)} i avstämningen nedan.",
                    {"type": "anchor", "label": "Gå till avstämningen", "to": "reconciliation"},
                )
            )
    bank_rows = [r for r in rows if r["kind"] != "tax_account" and r["status"] == "ok"]
    if bank_rows and not any(r["status"] == "differs" and r["kind"] != "tax_account" for r in rows):
        add(
            Check(
                "bank",
                "ok",
                "Banksaldot stämmer med kontoutdraget",
                ", ".join(str(r["account_number"]) for r in bank_rows) + " är avstämda.",
            )
        )

    # the next year must not be closed already
    nxt = fiscal_year_service.next_fiscal_year(db, fiscal_year)
    if nxt is not None and nxt.is_closed:
        add(
            Check(
                "next_year_closed",
                "blocking",
                f"{nxt.label} är redan stängt",
                f"Bokslutet för {fiscal_year.label} ändrar ingående balanser i {nxt.label}. Öppna {nxt.label} igen först.",
            )
        )
    return checks


def check_counts(checks: list[Check]) -> dict:
    return {
        "ok": sum(1 for c in checks if c.severity == "ok"),
        "warning": sum(1 for c in checks if c.severity == "warning" and not c.acknowledged),
        "acknowledged": sum(1 for c in checks if c.severity == "warning" and c.acknowledged),
        "blocking": sum(1 for c in checks if c.severity == "blocking"),
    }


# ---------------------------------------------------------------------------
# completing, reopening, and what comes after
# ---------------------------------------------------------------------------


def _json_default(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    return str(value)


def _snapshot(plan: Plan, series: str) -> str:
    data = {
        "series": series,
        "form": plan.profile.form.value if plan.profile else None,
        "result_before_closing": plan.result_before_closing,
        "depreciation": plan.depreciation,
        "adjustments_effect": plan.adjustments_effect,
        "result_after_adjustments": plan.result_after_adjustments,
        "final_result": plan.final_result,
        "tax": plan.tax,
        "funds": [f.as_dict() for f in plan.funds],
        "rates": plan.rates.as_dict(),
    }
    return json.dumps(data, ensure_ascii=False, default=_json_default)


def complete(
    db: Session,
    company: Company,
    fiscal_year: FiscalYear,
    closing: YearEndClosing,
    user: User | None,
    today: date | None = None,
) -> dict:
    """Book the closing, close and lock the year, and open the next one."""
    lock_for_booking(db, closing)
    assert_editable(closing)
    checks = run_checks(db, company, fiscal_year, closing, today)
    blocking = [c for c in checks if c.severity == "blocking"]
    if blocking:
        raise ClosingError("Bokslutet kan inte slutföras: " + "; ".join(c.title.lower() for c in blocking) + ".")
    open_warnings = [c for c in checks if c.severity == "warning" and not c.acknowledged]
    if open_warnings:
        raise ClosingError("Kvittera varningarna först: " + "; ".join(c.title.lower() for c in open_warnings) + ".")

    remaining = [item for item in checklist(fiscal_year, closing) if item["status"] == "open"]
    if remaining:
        raise ClosingError(f"Gå igenom checklistan först: {len(remaining)} punkter är inte markerade.")

    plan = build_plan(db, company, fiscal_year, closing)
    if plan.profile is None:
        raise ClosingError("Bolagsform saknas")
    series = closing_series(db, closing)

    if any(entry.key == "fund_allocation" for entry in plan.closing_entries):
        tax_year = fiscal_year.end_date.year
        account_service.ensure_account(
            db, company.id, fiscal_year.id, plan.tax["fund_account"], name=f"Periodiseringsfond {tax_year}"
        )
    closing_ids: list[int] = []
    for entry in plan.closing_entries:
        verification = ledger_service.post_verification(
            db,
            company_id=company.id,
            fiscal_year=fiscal_year,
            series=series,
            transaction_date=entry.transaction_date,
            description=entry.description,
            lines=entry.lines,
            year_end=True,
        )
        closing_ids.append(verification.id)
        if entry.key == "depreciation":
            fixed_asset_service.record_booked_depreciation(db, plan.pending_depreciation, fiscal_year, verification)

    # lock the year: the verifications, and the period up to the last day
    db.query(Verification).filter(Verification.fiscal_year_id == fiscal_year.id, Verification.locked.is_(False)).update(
        {"locked": True}, synchronize_session=False
    )
    through = ledger_service.locked_through(db, company.id)
    if through is None or through < fiscal_year.end_date:
        lock = ledger_service.lock_period(
            db, company.id, fiscal_year.end_date, user, note=f"Bokslut {fiscal_year.label}"
        )
        closing.period_lock_id = lock.id

    # the next year: chart, opening balances, the first day's entries
    next_year, created = fiscal_year_service.ensure_next_fiscal_year(db, fiscal_year)
    fiscal_year_service.carry_opening_balances(db, fiscal_year, next_year)
    next_series = series_for_year(db, company.id, next_year.id)
    next_ids: list[int] = []
    for entry in plan.next_year_entries:
        verification = ledger_service.post_verification(
            db,
            company_id=company.id,
            fiscal_year=next_year,
            series=next_series,
            transaction_date=next_year.start_date,
            description=entry.description,
            lines=entry.lines,
            year_end=True,
        )
        next_ids.append(verification.id)
    differences = fiscal_year_service.opening_balance_differences(db, fiscal_year, next_year)
    if differences:
        raise ClosingError(
            "Ingående balanser för nästa år blev fel efter bokslutet: "
            + ", ".join(str(d["account_number"]) for d in differences[:5])
        )

    fiscal_year.is_closed = True
    closing.status = ClosingStatus.COMPLETED
    closing.current_step = 5
    closing.completed_at = datetime.utcnow()
    closing.completed_by = user_label(user)
    _remember(closing, "verification_ids", closing_ids)
    _remember(closing, "next_year_verification_ids", next_ids)
    closing.summary = _snapshot(plan, series)
    add_event(
        db,
        closing,
        "completed",
        user,
        details={"verifications": closing_ids, "next_year": next_ids, "next_year_created": created},
    )
    db.flush()
    return {
        "verifications": closing_ids,
        "next_year_verifications": next_ids,
        "next_fiscal_year_id": next_year.id,
        "next_fiscal_year_created": created,
    }


def get_for_reopen(db: Session, fiscal_year: FiscalYear) -> YearEndClosing | None:
    """The closing to reopen. A year closed before Reknir had year-end closing has no
    record of it, so one is made: like any year whose bokslut was made elsewhere."""
    closing = get_closing(db, fiscal_year)
    if closing is None and fiscal_year.is_closed:
        closing = YearEndClosing(
            company_id=fiscal_year.company_id, fiscal_year_id=fiscal_year.id, status=ClosingStatus.CLOSED_ELSEWHERE
        )
        db.add(closing)
        db.flush()
    return closing


def reopen(
    db: Session, company: Company, fiscal_year: FiscalYear, closing: YearEndClosing, user: User | None, reason: str
) -> dict:
    """Open a closed year again: every closing entry is reversed (in both years),
    the year is opened and the next year's opening balances follow."""
    from app.models.compliance import PeriodLock

    if not reason or not reason.strip():
        raise ClosingError("Skriv varför året öppnas igen")
    lock_for_booking(db, closing)
    next_year = fiscal_year_service.next_fiscal_year(db, fiscal_year)
    if (
        closing.status in (ClosingStatus.COMPLETED, ClosingStatus.CLOSED_ELSEWHERE)
        and next_year is not None
        and next_year.is_closed
    ):
        raise ClosingError(f"{next_year.label} är stängt. Öppna det året först.")
    if closing.status == ClosingStatus.CLOSED_ELSEWHERE:
        fiscal_year.is_closed = False
        closing.status = ClosingStatus.IN_PROGRESS
        closing.current_step = 1
        add_event(db, closing, "reopened", user, reason=reason.strip())
        return {"reversals": []}
    if closing.status != ClosingStatus.COMPLETED:
        raise ClosingError("Bokslutet är inte slutfört")
    if closing.declaration_filed_on or closing.annual_report_filed_on:
        raise ClosingError(
            "Deklarationen eller årsredovisningen är markerad som inlämnad, så året kan inte öppnas igen. "
            "Fel rättas i nästa års bokföring, eller med en rättelse till Skatteverket."
        )
    if closing.appropriation_verification_id:
        raise ClosingError(
            "Vinstdispositionen är bokförd. Årsstämman har fastställt bokslutet, så året kan inte öppnas."
        )

    fiscal_year.is_closed = False
    db.flush()
    reversals: list[int] = []
    for field_name, label in (("next_year_verification_ids", "next"), ("verification_ids", "closing")):
        for vid in reversed(closing.get_list(field_name)):
            original = db.get(Verification, vid)
            if original is None or original.reversed_by_verification_id is not None:
                continue
            reversal = ledger_service.create_reversal(
                db,
                original,
                user,
                description=f"Bokslut {fiscal_year.label} öppnat igen: {original.description}",
                transaction_date=original.transaction_date,
                year_end=True,
            )
            reversals.append(reversal.id)
            if label == "closing":
                fixed_asset_service.remove_booked_depreciation(db, vid)
    if closing.period_lock_id:
        lock = db.get(PeriodLock, closing.period_lock_id)
        if lock is not None:
            db.delete(lock)
        closing.period_lock_id = None
    if next_year is not None:
        fiscal_year_service.carry_opening_balances(db, fiscal_year, next_year)

    closing.status = ClosingStatus.IN_PROGRESS
    closing.current_step = 4
    closing.completed_at = None
    closing.completed_by = None
    closing.set_list("verification_ids", [])
    closing.set_list("next_year_verification_ids", [])
    closing.set_list("all_verification_ids", closing.get_list("all_verification_ids") + reversals)
    closing.summary = None
    add_event(db, closing, "reopened", user, reason=reason.strip(), details={"reversals": reversals})
    db.flush()
    return {"reversals": reversals}


def book_appropriation(
    db: Session,
    company: Company,
    fiscal_year: FiscalYear,
    closing: YearEndClosing,
    user: User | None,
    meeting_date: date,
    dividend: Decimal,
) -> Verification:
    """The årsstämma's decision on last year's result (vinstdisposition), booked in
    the year the meeting is held: 2098 is emptied into dividend (2898) and
    retained earnings (2091)."""
    profile = company_forms.get_profile(company)
    if profile is None or not profile.has_profit_appropriation:
        raise ClosingError("Vinstdisposition görs bara i aktiebolag")
    lock_for_booking(db, closing)
    if closing.status != ClosingStatus.COMPLETED:
        raise ClosingError("Slutför bokslutet först")
    if closing.appropriation_verification_id:
        raise ClosingError("Vinstdispositionen är redan bokförd")
    if meeting_date <= fiscal_year.end_date:
        raise ClosingError("Årsstämman hålls efter räkenskapsårets slut")
    dividend = _d(dividend)
    if dividend < 0:
        raise ClosingError("Utdelningen kan inte vara negativ")
    meeting_year = fixed_asset_service.fiscal_year_for_date(db, company.id, meeting_date)
    if meeting_year is None:
        raise ClosingError(f"Inget räkenskapsår omfattar {meeting_date.isoformat()}")
    balances = fiscal_year_service.closing_balances(db, meeting_year)
    carried = -balances.get(2098, ZERO)
    free_equity = -_sum_range(balances, 2090, 2098)
    if dividend > 0 and dividend > free_equity:  # without a dividend, a loss can always be carried
        raise ClosingError(f"Utdelningen kan inte vara större än det fria egna kapitalet ({_kr_text(free_equity)}).")
    if carried == 0 and dividend == 0:
        raise ClosingError("Det finns inget resultat att disponera på 2098")
    lines = [
        _signed(2098, carried, "Föregående års resultat"),
        PostingLine(2898, credit=dividend, description="Beslutad utdelning"),
        _signed(2091, -(carried - dividend), "Balanseras i ny räkning"),
    ]
    verification = ledger_service.post_verification(
        db,
        company_id=company.id,
        fiscal_year=meeting_year,
        series="A",
        transaction_date=meeting_date,
        description=f"Vinstdisposition enligt årsstämma {meeting_date.isoformat()}",
        lines=lines,
    )
    closing.meeting_date = meeting_date
    closing.dividend = dividend
    closing.appropriation_verification_id = verification.id
    add_event(db, closing, "appropriation", user, details={"verification": verification.id, "dividend": str(dividend)})
    return verification


def undo_appropriation(db: Session, verification_id: int, user: User | None) -> None:
    """The verification of a vinstdisposition is cancelled: it can be booked again."""
    for closing in (
        db.query(YearEndClosing).filter(YearEndClosing.appropriation_verification_id == verification_id).all()
    ):
        closing.appropriation_verification_id = None
        closing.meeting_date = None
        closing.dividend = None
        add_event(db, closing, "appropriation_undone", user, details={"verification": verification_id})
    db.flush()


FILING_KINDS = {"declaration": "declaration_filed_on", "annual_report": "annual_report_filed_on"}


def set_filed(
    db: Session, company: Company, closing: YearEndClosing, kind: str, filed_on: date | None, user: User | None
) -> None:
    if kind not in FILING_KINDS:
        raise ClosingError(f"Okänd handling: {kind}")
    profile = company_forms.get_profile(company)
    if kind == "annual_report" and (profile is None or not profile.annual_report_required):
        raise ClosingError("Årsredovisning lämnas bara av aktiebolag")
    if closing.status != ClosingStatus.COMPLETED:
        raise ClosingError("Slutför bokslutet först")
    setattr(closing, FILING_KINDS[kind], filed_on)
    add_event(db, closing, f"{kind}_{'filed' if filed_on else 'unfiled'}", user, details={"date": filed_on})


def mark_closed_elsewhere(
    db: Session, fiscal_year: FiscalYear, user: User | None, note: str | None, today: date | None = None
) -> YearEndClosing:
    """For a year whose bokslut was made in another program (often an imported year)."""
    today = today or date.today()
    if fiscal_year.is_closed:
        raise ClosingError(f"{fiscal_year.label} är redan stängt")
    if today <= fiscal_year.end_date:
        raise ClosingError(f"{fiscal_year.label} är inte slut ännu")
    closing = get_closing(db, fiscal_year)
    if closing is None:
        closing = YearEndClosing(
            company_id=fiscal_year.company_id, fiscal_year_id=fiscal_year.id, status=ClosingStatus.CLOSED_ELSEWHERE
        )
        db.add(closing)
        db.flush()
    elif closing.status == ClosingStatus.COMPLETED:
        raise ClosingError("Bokslutet är redan slutfört i Reknir")
    else:
        closing.status = ClosingStatus.CLOSED_ELSEWHERE
    fiscal_year.is_closed = True
    add_event(db, closing, "closed_elsewhere", user, reason=(note or "").strip() or None)
    return closing


def status_of(fiscal_year: FiscalYear, closing: YearEndClosing | None) -> str:
    if closing is not None:
        return closing.status
    return ClosingStatus.CLOSED_ELSEWHERE if fiscal_year.is_closed else "not_started"


# ---------------------------------------------------------------------------
# views for the API
# ---------------------------------------------------------------------------


def step_list(profile: company_forms.CompanyFormProfile | None) -> list[dict]:
    out = []
    for number, key, label in STEPS:
        if key == "tax" and profile is not None and not profile.books_income_tax:
            label = "Resultat och eget kapital"
        out.append({"number": number, "key": key, "label": label})
    return out


def _line_views(lines: list[PostingLine], names: dict[int, str]) -> list[dict]:
    return [
        {
            "account_number": line.account_number,
            "account_name": names.get(line.account_number) or account_service.default_name(line.account_number),
            "debit": _d(line.debit),
            "credit": _d(line.credit),
            "description": line.description,
        }
        for line in lines
    ]


def _verification_view(v: Verification) -> dict:
    lines = [
        {
            "account_number": line.account.account_number,
            "account_name": line.account.name,
            "debit": _d(line.debit),
            "credit": _d(line.credit),
            "description": line.description,
        }
        for line in v.transaction_lines
    ]
    return {
        "id": v.id,
        "label": f"{v.series}{v.verification_number}",
        "description": v.description,
        "transaction_date": v.transaction_date,
        "amount": sum((_d(line.debit) for line in v.transaction_lines), ZERO),
        "lines": lines,
        "reversed": v.reversed_by_verification_id is not None,
    }


def _next_label(fiscal_year: FiscalYear) -> str:
    start = fiscal_year.end_date + timedelta(days=1)
    end_year = start.year + (0 if start.month == 1 and start.day == 1 else 1)
    return str(start.year) if end_year == start.year else f"{start.year}/{end_year}"


def plan_view(db: Session, company: Company, fiscal_year: FiscalYear, closing: YearEndClosing) -> dict:
    """What will be booked (or, once completed, what was booked) in both years."""
    next_year = fiscal_year_service.following_fiscal_year(db, fiscal_year)
    if closing.status == ClosingStatus.COMPLETED:
        booked = [db.get(Verification, vid) for vid in closing.get_list("verification_ids")]
        booked_next = [db.get(Verification, vid) for vid in closing.get_list("next_year_verification_ids")]
        closing_entries = [_verification_view(v) for v in booked if v]
        next_entries = [_verification_view(v) for v in booked_next if v]
        summary = closing.get_summary()
        return {
            "booked": True,
            "series": closing.series,
            "closing_entries": closing_entries,
            "next_year_entries": next_entries,
            "next_year_label": next_year.label if next_year else None,
            "next_year_start": next_year.start_date if next_year else fiscal_year.end_date + timedelta(days=1),
            "total": sum((e["amount"] for e in closing_entries), ZERO),
            "final_result": _d(summary.get("final_result")),
            "result_accounts_closed": True,
            "notes": [],
        }

    plan = build_plan(db, company, fiscal_year, closing)
    series = closing.series or series_for_year(db, company.id, fiscal_year.id)
    names = {n: a.name for n, a in _accounts_by_number(db, fiscal_year).items()}
    tax_year = fiscal_year.end_date.year
    for entry in plan.entries:
        for line in entry.lines:
            if line.account_number not in names and account_service.is_periodiseringsfond_account(line.account_number):
                names[line.account_number] = f"Periodiseringsfond {fund_year(line.account_number, tax_year)}"
    first = ledger_service.upcoming_verification_number(db, company.id, series, fiscal_year.id)
    next_series = series_for_year(db, company.id, next_year.id) if next_year else "B"
    next_first = (
        ledger_service.upcoming_verification_number(db, company.id, next_series, next_year.id) if next_year else 1
    )
    next_names = dict(names)
    if next_year is not None:
        next_names.update({n: a.name for n, a in _accounts_by_number(db, next_year).items()})

    def view(entries: list[PlannedEntry], prefix: str, start: int, names_: dict[int, str]) -> list[dict]:
        return [
            {
                "key": e.key,
                "label": f"{prefix}{start + i}",
                "description": e.description,
                "transaction_date": e.transaction_date,
                "amount": e.amount,
                "lines": _line_views(e.lines, names_),
            }
            for i, e in enumerate(entries)
        ]

    closing_entries = view(plan.closing_entries, series, first, names)
    return {
        "booked": False,
        "series": series,
        "closing_entries": closing_entries,
        "next_year_entries": view(plan.next_year_entries, next_series, next_first, next_names),
        "next_year_label": next_year.label if next_year else _next_label(fiscal_year),
        "next_year_start": next_year.start_date if next_year else fiscal_year.end_date + timedelta(days=1),
        "total": sum((e["amount"] for e in closing_entries), ZERO),
        "final_result": plan.final_result,
        "result_accounts_closed": _result(plan.balances_after, 3000, 8999) == 0,
        "notes": plan.notes,
    }


def adjustments_view(db: Session, company: Company, fiscal_year: FiscalYear, closing: YearEndClosing) -> dict:
    plan = build_plan(db, company, fiscal_year, closing)
    accounts = _accounts_by_number(db, fiscal_year)
    assets = [
        {
            "id": asset.id,
            "name": asset.name,
            "acquisition_date": asset.acquisition_date,
            "acquisition_cost": _d(asset.acquisition_cost),
            "depreciation": amount,
            "expense_account": asset.expense_account,
            "accumulated_account": asset.accumulated_account,
        }
        for asset, amount in plan.pending_depreciation
    ]
    limit = tax_rates.accrual_limit(
        plan.profile is not None and plan.profile.follows_k2,
        fiscal_year.start_date,
        fiscal_year.end_date,
        first_year=fiscal_year_service.previous_fiscal_year(db, fiscal_year) is None,
    )
    ledger_balances = fiscal_year_service.closing_balances(db, fiscal_year)
    stock_account = suggested_stock_account(
        ledger_balances, {a.debit_account for a in closing.adjustments if a.kind == "inventory"}
    )
    # a firm with a förenklat årsbokslut does not have to take up a small stock (SKV 282, BFNAR 2006:1 6.47)
    simplified = plan.tax.get("simplified_accounts", {}).get("value", False)
    adjustments = []
    for adj in closing.adjustments:
        kind = ADJUSTMENT_KINDS.get(adj.kind)
        adjustments.append(
            {
                "id": adj.id,
                "kind": adj.kind,
                "kind_label": kind.label if kind else adj.kind,
                "description": adj.description,
                "debit_account": adj.debit_account,
                "debit_account_name": accounts[adj.debit_account].name
                if adj.debit_account in accounts
                else account_service.default_name(adj.debit_account),
                "credit_account": adj.credit_account,
                "credit_account_name": accounts[adj.credit_account].name
                if adj.credit_account in accounts
                else account_service.default_name(adj.credit_account),
                "amount": _d(adj.amount),
                "reverse_next_year": adj.reverse_next_year,
                "result_effect": plan.adjustment_effects.get(adj.id, ZERO),
            }
        )
    return {
        "kinds": [
            {
                "key": k.key,
                "label": k.label,
                "description": k.description,
                "posting": f"{stock_account} Lager · {STOCK_ACCOUNTS[stock_account]} Förändring"
                if k.key == "inventory"
                else k.posting,
                "debit_account": stock_account if k.key == "inventory" else k.debit_account,
                "credit_account": STOCK_ACCOUNTS[stock_account] if k.key == "inventory" else k.credit_account,
                "reverse_next_year": k.reverse_next_year,
                "amount_is_balance": k.amount_is_balance,
            }
            for k in ADJUSTMENT_KINDS.values()
        ],
        "adjustments": adjustments,
        "depreciation": {"assets": assets, "total": plan.depreciation},
        "result": {
            "before_closing": plan.result_before_closing,
            "depreciation": -plan.depreciation,
            "adjustments": plan.adjustments_effect,
            "after_adjustments": plan.result_before_closing - plan.depreciation + plan.adjustments_effect,
        },
        "accrual_limit": limit,
        "accrual_help": accrual_help(plan.profile, limit),
        "stock_accounts": [{"account": n, "change_account": change} for n, change in STOCK_ACCOUNTS.items()],
        # what the checks ask the user to book with Annan justering
        "other_accounts": sorted(
            {1228, 7730}
            | {
                item[key]
                for item in fixed_asset_service.outside_register(ledger_balances)
                for key in ("expense_account", "accumulated_account")
            }
        ),
        "stock_exempt_up_to": plan.rates.half_price_base_amount if simplified else None,
        "vacation_social_fee_rate": plan.rates.employer_contribution_rate,
        # names of the accounts the adjustment dialog suggests or books, also those not yet in the chart
        "account_names": {
            str(number): accounts[number].name if number in accounts else name
            for number, name in account_service.BAS_ACCOUNT_NAMES.items()
        },
        "balances": {
            "2920": -_d(ledger_balances.get(2920)),
            **{str(n): _d(ledger_balances.get(n)) for n in STOCK_ACCOUNTS},
        },
    }


def _share_capital(balances: dict[int, Decimal], accounts: dict[int, Account]) -> Decimal:
    if balances.get(2081):
        return -balances[2081]
    named = [n for n, a in accounts.items() if 2000 <= n <= 2099 and "aktiekapital" in (a.name or "").lower()]
    return -sum((balances.get(n, ZERO) for n in named), ZERO)


def tax_view(db: Session, company: Company, fiscal_year: FiscalYear, closing: YearEndClosing) -> dict:
    if closing.status == ClosingStatus.COMPLETED:
        summary = closing.get_summary()
        return {"booked": True, **summary}
    plan = build_plan(db, company, fiscal_year, closing)
    accounts = _accounts_by_number(db, fiscal_year)
    after = plan.balances_after
    out: dict = {
        "booked": False,
        "form": plan.profile.form.value if plan.profile else None,
        "result_before_closing": plan.result_before_closing,
        "depreciation": plan.depreciation,
        "adjustments_effect": plan.adjustments_effect,
        "result_after_adjustments": plan.result_after_adjustments,
        "final_result": plan.final_result,
        "tax": plan.tax,
        "funds": [f.as_dict() for f in plan.funds],
        "rates": plan.rates.as_dict(),
        "notes": plan.notes,
        "voluntary_reversals": closing.get_list("voluntary_reversals"),
    }
    if plan.profile is not None and plan.profile.has_profit_appropriation:
        # untaxed reserves are part equity, part deferred tax (25 kap. 14 § aktiebolagslagen)
        reserves = _kr(-_sum_range(after, 2100, 2199) * (1 - plan.rates.corporate_tax_rate))
        equity = -_sum_range(after, 2000, 2099) + reserves
        share_capital = _share_capital(after, accounts)
        out["control_balance"] = {
            "equity": equity,
            "from_untaxed_reserves": reserves,
            "share_capital": share_capital,
            "needed": share_capital > 0 and equity < share_capital / 2,
        }
    if plan.profile is not None and not plan.profile.books_income_tax:
        rows = []
        opening = {n: _d(a.opening_balance) for n, a in accounts.items()}
        for number in range(2010, 2020):
            ub = after.get(number, ZERO)
            if number == 2010:
                value = -opening.get(2010, ZERO)
            else:
                value = -ub
            if value:
                rows.append(
                    {
                        "account_number": number,
                        "name": accounts[number].name if number in accounts else account_service.default_name(number),
                        "amount": value,
                    }
                )
        out["equity"] = {"rows": rows, "total": -_sum_range(after, 2010, 2019)}
    return out


def overview(
    db: Session, company: Company, fiscal_year: FiscalYear, user: User | None, today: date | None = None
) -> dict:
    from app.services import deadline_service

    today = today or date.today()
    closing = get_closing(db, fiscal_year)
    profile = company_forms.get_profile(company)
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    previous_closing = get_closing(db, previous) if previous else None
    following = fiscal_year_service.next_fiscal_year(db, fiscal_year)
    deadlines = [
        d.as_dict()
        for d in sorted(deadline_service.annual_deadlines(db, company, fiscal_year, today=today), key=lambda d: d.due)
    ]
    data = {
        "fiscal_year": {
            "id": fiscal_year.id,
            "label": fiscal_year.label,
            "start_date": fiscal_year.start_date,
            "end_date": fiscal_year.end_date,
            "is_closed": fiscal_year.is_closed,
        },
        "status": status_of(fiscal_year, closing),
        "current_step": closing.current_step if closing else 0,
        "steps": step_list(profile),
        "year_ended": today > fiscal_year.end_date,
        "company": {
            "name": company.name,
            "org_number": company.org_number,
            "company_form": company.company_form.value if company.company_form else None,
            "accounting_basis": company.accounting_basis.value,
            "is_vat_registered": company.is_vat_registered,
            "vat_reporting_period": company.vat_reporting_period.value,
        },
        "profile": profile.as_dict() if profile else None,
        "suggested_company_form": (
            company_forms.suggest_company_form(company.org_number).value
            if profile is None and company_forms.suggest_company_form(company.org_number)
            else None
        ),
        "series": closing.series if closing else None,
        "completed_at": closing.completed_at if closing else None,
        "completed_by": closing.completed_by if closing else None,
        "declaration_filed_on": closing.declaration_filed_on if closing else None,
        "annual_report_filed_on": closing.annual_report_filed_on if closing else None,
        "meeting_date": closing.meeting_date if closing else None,
        "dividend": closing.dividend if closing else None,
        "appropriation_verification_id": closing.appropriation_verification_id if closing else None,
        "acknowledgements": closing.get_list("acknowledgements") if closing else [],
        "events": [
            {
                "event": e.event,
                "reason": e.reason,
                "user_name": e.user_name,
                "created_at": e.created_at,
            }
            for e in (closing.events if closing else [])
        ],
        "previous_year": {
            "id": previous.id,
            "label": previous.label,
            "is_closed": previous.is_closed,
            "status": status_of(previous, previous_closing),
        }
        if previous
        else None,
        "deadlines": deadlines,
        "appropriation_base": _appropriation_base(db, fiscal_year)
        if closing is not None
        and closing.status == ClosingStatus.COMPLETED
        and profile is not None
        and profile.has_profit_appropriation
        else None,
        "can_reopen": bool(
            status_of(fiscal_year, closing) in (ClosingStatus.COMPLETED, ClosingStatus.CLOSED_ELSEWHERE)
            and not (
                closing
                and (
                    closing.declaration_filed_on
                    or closing.annual_report_filed_on
                    or closing.appropriation_verification_id
                )
            )
            and not (following is not None and following.is_closed)
        ),
        "is_admin": bool(user and user.is_admin),
    }
    return data


def _appropriation_base(db: Session, fiscal_year: FiscalYear) -> dict | None:
    """What the annual meeting decides on, from the next year's balances."""
    nxt = fiscal_year_service.next_fiscal_year(db, fiscal_year)
    if nxt is None:
        return None
    balances = fiscal_year_service.closing_balances(db, nxt)
    return {
        "retained": -balances.get(2091, ZERO),
        "carried": -balances.get(2098, ZERO),
        "free_equity": -_sum_range(balances, 2090, 2098),
        "meeting_year_label": nxt.label,
    }


def summary_for_completion(
    db: Session, company: Company, fiscal_year: FiscalYear, closing: YearEndClosing, today: date | None = None
) -> dict:
    """What the Slutför step shows: checks, checklist, reconciliation, tax, result."""
    checks = run_checks(db, company, fiscal_year, closing, today)
    counts = check_counts(checks)
    items = checklist(fiscal_year, closing)
    balances = fiscal_year_service.closing_balances(db, fiscal_year)
    rows = reconciliation_rows(db, fiscal_year, closing, balances)
    plan = build_plan(db, company, fiscal_year, closing)
    open_items = [i for i in items if i["status"] == "open"]
    return {
        "checks": counts,
        "checklist": {"done": len(items) - len(open_items), "total": len(items)},
        "reconciliation": {
            "ok": all(r["status"] == "ok" for r in rows if r["kind"] != "tax_account"),
            "rows": len(rows),
        },
        "tax": plan.tax.get("tax") if plan.tax.get("kind") == "INK2" else None,
        "allocation": plan.tax.get("allocation"),
        "final_result": plan.final_result,
        "can_complete": counts["blocking"] == 0 and counts["warning"] == 0 and not open_items,
        "blocking": [c.title for c in checks if c.severity == "blocking"],
        "warnings": [c.title for c in checks if c.severity == "warning" and not c.acknowledged],
        "open_checklist": [i["title"] for i in open_items],
    }
