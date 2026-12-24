"""Fixed asset register: depreciation plans, reconciliation with the ledger, disposals.

Depreciation according to plan (avskrivning enligt plan) is linear over the
useful life, month by month from the month the asset was acquired; the month
it is sold in is not counted. The plan is kept exact and rounded to whole
kronor per fiscal year from the accumulated amount, so the yearly amounts
always add up to the depreciable amount (cost minus residual value).

K2 (BFNAR 2016:10) lets a small company use five years for inventarier, which
is the default. Assets below half a prisbasbelopp (inventarier av mindre
värde) may be expensed directly and need not be registered.

The year-end closing books the year's planned depreciation and records it per
asset in FixedAssetDepreciation; a disposal books the depreciation up to the
disposal and removes the asset from the accounts.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.fiscal_year import FiscalYear
from app.models.fixed_asset import FixedAsset, FixedAssetDepreciation
from app.models.verification import TransactionLine, Verification
from app.services import fiscal_year_service, ledger_service
from app.services.ledger_service import PostingLine

ZERO = Decimal("0")
KR = Decimal("1")

GAIN_ACCOUNT = 3973  # Vinst vid avyttring av maskiner och inventarier
LOSS_ACCOUNT = 7973  # Förlust vid avyttring av maskiner och inventarier
SALES_VAT_ACCOUNT = 2611  # Utgående moms 25 %


@dataclass(frozen=True)
class AssetCategory:
    key: str
    label: str
    asset_account: int
    accumulated_account: int
    expense_account: int

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "asset_account": self.asset_account,
            "accumulated_account": self.accumulated_account,
            "expense_account": self.expense_account,
        }


CATEGORIES: dict[str, AssetCategory] = {
    c.key: c
    for c in [
        AssetCategory("inventarier", "Inventarier och verktyg", 1220, 1229, 7832),
        AssetCategory("datorer", "Datorer", 1250, 1259, 7835),
        AssetCategory("bilar", "Bilar och andra transportmedel", 1240, 1249, 7834),
        AssetCategory("maskiner", "Maskiner och andra tekniska anläggningar", 1210, 1219, 7831),
    ]
}
DEFAULT_LIFE_MONTHS = 60
DEFAULT_CATEGORY = "inventarier"

# Never depreciated: art and animals (djur som klassificeras som anläggningstillgång)
NOT_DEPRECIATED = (1291, 1292)

# Assets that are depreciated but have no category here: accounts, the cost
# accounts their depreciation is booked on, and what they are called
OUTSIDE_REGISTER = [
    ((1010, 1079), (7810, 7819), "immateriella tillgångar"),
    ((1090, 1099), (7810, 7819), "immateriella tillgångar"),
    ((1120, 1129), (7840, 7849), "ombyggnad av hyrd lokal"),
]


def _is_machinery(account_number: int) -> bool:
    """12xx but for 128x, pågående nyanläggningar and förskott, which are not in use yet."""
    return 1200 <= account_number <= 1279 or 1290 <= account_number <= 1299


def is_asset_account(account_number: int) -> bool:
    """An account with the cost of machinery or inventarier, which belong in the register."""
    return _is_machinery(account_number) and account_number % 10 not in (8, 9) and account_number not in NOT_DEPRECIATED


def is_accumulated_account(account_number: int) -> bool:
    return _is_machinery(account_number) and account_number % 10 == 9


def accounts_for_purchase(asset_account: int) -> AssetCategory:
    """The category a purchase on this account most likely belongs to, with the asset
    kept on the account it was bought on (1221 -> 1221/1229/7832)."""
    category = next((c for c in CATEGORIES.values() if c.asset_account == asset_account), None)
    if category is None:
        decade = asset_account // 10 * 10
        category = next((c for c in CATEGORIES.values() if c.asset_account == decade), CATEGORIES[DEFAULT_CATEGORY])
        return replace(category, asset_account=asset_account, accumulated_account=decade + 9)
    return category


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------


def _month(d: date) -> int:
    return d.year * 12 + d.month - 1


def _round_kr(amount: Decimal) -> Decimal:
    return amount.quantize(KR, rounding=ROUND_HALF_UP)


def depreciable_amount(asset: FixedAsset) -> Decimal:
    return max(Decimal(asset.acquisition_cost) - Decimal(asset.residual_value or 0), ZERO)


def _planned_exact(asset: FixedAsset, through: date) -> Decimal:
    """Planned accumulated depreciation at the end of ``through``'s month, unrounded."""
    total = depreciable_amount(asset)
    if total == 0 or not asset.useful_life_months:
        return ZERO
    last = _month(through)
    if asset.disposed_date is not None:
        last = min(last, _month(asset.disposed_date) - 1)
    first = _month(asset.acquisition_date)
    monthly = total / asset.useful_life_months
    opening = Decimal(asset.opening_accumulated_depreciation or 0)
    if asset.opening_accumulated_as_of is not None and opening > 0:
        as_of = _month(asset.opening_accumulated_as_of)
        if last < as_of:
            return min(monthly * max(0, last - first + 1), opening, total)
        return min(opening + monthly * (last - as_of), total)
    months = max(0, min(last - first + 1, asset.useful_life_months))
    return min(monthly * months, total)


def accumulated_at(asset: FixedAsset, day: date) -> Decimal:
    """Planned accumulated depreciation, whole kronor, at the end of ``day``'s month."""
    return _round_kr(_planned_exact(asset, day))


def accumulated_before(asset: FixedAsset, start: date, end: date) -> Decimal:
    """Accumulated depreciation the period starts from.

    Depreciation up to ``opening_accumulated_as_of`` was booked in the other
    program, so a period that has days up to that date starts from what was
    accumulated then: only what comes after it is left to book.
    """
    as_of = asset.opening_accumulated_as_of
    if as_of is not None and Decimal(asset.opening_accumulated_depreciation or 0) > 0 and start <= as_of:
        return accumulated_at(asset, min(as_of, end))
    return accumulated_at(asset, start - timedelta(days=1))


def planned_for_period(asset: FixedAsset, start: date, end: date) -> Decimal:
    return max(accumulated_at(asset, end) - accumulated_before(asset, start, end), ZERO)


def _booked(asset: FixedAsset) -> dict[int, Decimal]:
    return {d.fiscal_year_id: Decimal(d.amount) for d in asset.depreciations}


def is_held(asset: FixedAsset, start: date, end: date) -> bool:
    """The company owned the asset at some time between start and end."""
    return asset.acquisition_date <= end and (asset.disposed_date is None or asset.disposed_date >= start)


@dataclass
class YearFigures:
    accumulated_start: Decimal
    depreciation: Decimal
    accumulated_end: Decimal
    book_value_end: Decimal
    booked: bool
    disposed_in_year: bool

    def as_dict(self) -> dict:
        return {
            "accumulated_start": self.accumulated_start,
            "depreciation": self.depreciation,
            "accumulated_end": self.accumulated_end,
            "book_value_end": self.book_value_end,
            "booked": self.booked,
            "disposed_in_year": self.disposed_in_year,
        }


def year_figures(asset: FixedAsset, fiscal_year: FiscalYear) -> YearFigures:
    booked = _booked(asset)
    accumulated_start = accumulated_before(asset, fiscal_year.start_date, fiscal_year.end_date)
    if fiscal_year.id in booked:
        depreciation, is_booked = booked[fiscal_year.id], True
    else:
        depreciation, is_booked = planned_for_period(asset, fiscal_year.start_date, fiscal_year.end_date), False
    accumulated_end = accumulated_start + depreciation
    disposed_in_year = (
        asset.disposed_date is not None and fiscal_year.start_date <= asset.disposed_date <= fiscal_year.end_date
    )
    book_value = ZERO if disposed_in_year else Decimal(asset.acquisition_cost) - accumulated_end
    return YearFigures(accumulated_start, depreciation, accumulated_end, book_value, is_booked, disposed_in_year)


def fiscal_periods(db: Session, company_id: int, from_date: date, until_date: date) -> list[dict]:
    """Fiscal-year periods covering from_date..until_date: the company's real years,
    extended by twelve-month years before the first and after the last."""
    years = db.query(FiscalYear).filter(FiscalYear.company_id == company_id).order_by(FiscalYear.start_date).all()
    periods = [{"start": fy.start_date, "end": fy.end_date, "label": fy.label, "fiscal_year": fy} for fy in years]
    if not periods:
        periods = [
            {"start": date(from_date.year, 1, 1), "end": date(from_date.year, 12, 31), "label": str(from_date.year)}
        ]

    def shift(d: date, years_: int) -> date:
        try:
            return d.replace(year=d.year + years_)
        except ValueError:  # 29 February
            return d.replace(year=d.year + years_, day=28)

    def label(start: date, end: date) -> str:
        return str(start.year) if start.year == end.year else f"{start.year}/{end.year}"

    guard = 0
    while periods[0]["start"] > from_date and guard < 100:
        end = periods[0]["start"] - timedelta(days=1)
        start = shift(periods[0]["start"], -1)
        periods.insert(0, {"start": start, "end": end, "label": label(start, end)})
        guard += 1
    while periods[-1]["end"] < until_date and guard < 200:
        start = periods[-1]["end"] + timedelta(days=1)
        end = shift(start, 1) - timedelta(days=1)
        periods.append({"start": start, "end": end, "label": label(start, end)})
        guard += 1
    return [p for p in periods if p["end"] >= from_date and p["start"] <= until_date]


def _plan_end(asset: FixedAsset) -> date:
    """Last day depreciation can run: the end of the useful life, or the disposal."""
    if asset.disposed_date is not None:
        return asset.disposed_date
    months = asset.useful_life_months or 0
    first = _month(asset.acquisition_date)
    if asset.opening_accumulated_as_of is not None and Decimal(asset.opening_accumulated_depreciation or 0) > 0:
        monthly = depreciable_amount(asset) / months if months else ZERO
        remaining = depreciable_amount(asset) - Decimal(asset.opening_accumulated_depreciation)
        extra = int((remaining / monthly).to_integral_value(rounding=ROUND_CEILING)) if monthly else 0
        last = _month(asset.opening_accumulated_as_of) + max(extra, 0)
    else:
        last = first + months - 1
    year, month = divmod(max(last, first), 12)
    next_month = date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1)
    return next_month - timedelta(days=1)


def plan(db: Session, asset: FixedAsset) -> list[dict]:
    """The depreciation plan per fiscal year, with what is already booked."""
    booked = _booked(asset)
    rows = []
    for period in fiscal_periods(db, asset.company_id, asset.acquisition_date, _plan_end(asset)):
        fy = period.get("fiscal_year")
        if fy is not None and fy.id in booked:
            depreciation, status = booked[fy.id], "booked"
        else:
            depreciation = planned_for_period(asset, period["start"], period["end"])
            status = "pending" if fy is not None else "plan"
        accumulated = accumulated_at(asset, period["end"])
        if fy is not None and fy.id in booked:
            accumulated = accumulated_before(asset, period["start"], period["end"]) + depreciation
        disposed = asset.disposed_date is not None and period["start"] <= asset.disposed_date <= period["end"]
        rows.append(
            {
                "label": period["label"],
                "start_date": period["start"],
                "end_date": period["end"],
                "fiscal_year_id": fy.id if fy is not None else None,
                "depreciation": depreciation,
                "accumulated": accumulated,
                "book_value": ZERO if disposed else Decimal(asset.acquisition_cost) - accumulated,
                "status": status,
            }
        )
    return rows


# ---------------------------------------------------------------------------
# the register for a fiscal year
# ---------------------------------------------------------------------------


def assets_for_company(db: Session, company_id: int) -> list[FixedAsset]:
    return (
        db.query(FixedAsset)
        .filter(FixedAsset.company_id == company_id)
        .order_by(FixedAsset.acquisition_date, FixedAsset.id)
        .all()
    )


def register_for_year(db: Session, company_id: int, fiscal_year: FiscalYear) -> list[tuple[FixedAsset, YearFigures]]:
    return [
        (asset, year_figures(asset, fiscal_year))
        for asset in assets_for_company(db, company_id)
        if is_held(asset, fiscal_year.start_date, fiscal_year.end_date)
    ]


def pending_depreciation(db: Session, company_id: int, fiscal_year: FiscalYear) -> list[tuple[FixedAsset, Decimal]]:
    """The year's planned depreciation that is not booked yet: what the closing books."""
    return [
        (asset, figures.depreciation)
        for asset, figures in register_for_year(db, company_id, fiscal_year)
        if not figures.booked and figures.depreciation > 0
    ]


def depreciation_posting_lines(pending: list[tuple[FixedAsset, Decimal]]) -> list[PostingLine]:
    """One debit (7xxx) and one credit (12x9) per account pair."""
    by_pair: dict[tuple[int, int], Decimal] = defaultdict(lambda: ZERO)
    for asset, amount in pending:
        by_pair[(asset.expense_account, asset.accumulated_account)] += amount
    lines: list[PostingLine] = []
    for (expense, accumulated), amount in sorted(by_pair.items()):
        lines.append(PostingLine(expense, debit=amount, description="Avskrivningar enligt plan"))
        lines.append(PostingLine(accumulated, credit=amount, description="Avskrivningar enligt plan"))
    return lines


def record_booked_depreciation(
    db: Session, pending: list[tuple[FixedAsset, Decimal]], fiscal_year: FiscalYear, verification: Verification
) -> None:
    for asset, amount in pending:
        db.add(
            FixedAssetDepreciation(
                asset_id=asset.id, fiscal_year_id=fiscal_year.id, amount=amount, verification_id=verification.id
            )
        )
    db.flush()


def remove_booked_depreciation(db: Session, verification_id: int) -> int:
    """Forget the depreciation booked by a verification (it has been reversed)."""
    count = (
        db.query(FixedAssetDepreciation)
        .filter(FixedAssetDepreciation.verification_id == verification_id)
        .delete(synchronize_session=False)
    )
    db.expire_all()
    return count


def reconcile(db: Session, company_id: int, fiscal_year: FiscalYear) -> list[dict]:
    """The register against the ledger at the end of the year, per account.

    Asset accounts (12x0) are compared with the cost of the assets held at the
    end of the year; accumulated-depreciation accounts (12x9) with what has
    been booked through the year (the year's own depreciation counts once it is
    booked). A difference means an asset is missing in the register, or the
    accounts were posted by hand.
    """
    register_cost: dict[int, Decimal] = defaultdict(lambda: ZERO)
    register_accumulated: dict[int, Decimal] = defaultdict(lambda: ZERO)
    names: dict[int, str] = {}
    for asset in assets_for_company(db, company_id):
        held_at_end = asset.acquisition_date <= fiscal_year.end_date and (
            asset.disposed_date is None or asset.disposed_date > fiscal_year.end_date
        )
        register_cost.setdefault(asset.asset_account, ZERO)
        register_accumulated.setdefault(asset.accumulated_account, ZERO)
        if not held_at_end:
            continue
        figures = year_figures(asset, fiscal_year)
        register_cost[asset.asset_account] += Decimal(asset.acquisition_cost)
        register_accumulated[asset.accumulated_account] += figures.accumulated_start + (
            figures.depreciation if figures.booked else ZERO
        )

    balances = fiscal_year_service.closing_balances(db, fiscal_year)
    for account in db.query(Account).filter(Account.fiscal_year_id == fiscal_year.id):
        names[account.account_number] = account.name
    # also accounts with a balance but no asset in the register, e.g. 1221: without
    # an asset no depreciation would be booked
    for number, balance in balances.items():
        if balance and is_asset_account(number):
            register_cost.setdefault(number, ZERO)
        elif balance and is_accumulated_account(number):
            register_accumulated.setdefault(number, ZERO)

    rows = []
    for number, register in sorted(register_cost.items()):
        ledger = balances.get(number, ZERO)
        rows.append(_reconciliation_row(number, names, "asset", register, ledger))
    for number, register in sorted(register_accumulated.items()):
        ledger = -balances.get(number, ZERO)
        rows.append(_reconciliation_row(number, names, "accumulated", register, ledger))
    return [r for r in rows if r["register"] or r["ledger"]]


def outside_register(balances: dict[int, Decimal]) -> list[dict]:
    """Assets the register has no category for, with a value left and no depreciation
    booked this year: the user has to book it."""
    found = []
    for (first, last), (cost_first, cost_last), what in OUTSIDE_REGISTER:
        if any(v for n, v in balances.items() if cost_first <= n <= cost_last):
            continue
        for decade in range(first, last + 1, 10):
            accounts = {n: v for n, v in balances.items() if decade <= n <= decade + 9 and v}
            book_value = sum(accounts.values(), ZERO)
            if book_value > 0:
                cost = sorted(n for n in accounts if n % 10 not in (8, 9))
                found.append(
                    {
                        "accounts": cost,
                        "what": what,
                        "book_value": book_value,
                        "expense_account": cost_first,
                        "accumulated_account": decade + 9,
                    }
                )
    return found


def _reconciliation_row(number: int, names: dict[int, str], kind: str, register: Decimal, ledger: Decimal) -> dict:
    from app.services.account_service import default_name

    return {
        "account_number": number,
        "name": names.get(number) or default_name(number),
        "kind": kind,
        "register": register,
        "ledger": ledger,
        "difference": ledger - register,
    }


def purchase_candidates(db: Session, company_id: int, fiscal_year: FiscalYear) -> list[dict]:
    """Verifications in the year that debit an asset account (12xx) and are not linked to an
    asset, with the category and accounts the asset would get."""
    linked = {
        vid
        for (vid,) in db.query(FixedAsset.purchase_verification_id).filter(
            FixedAsset.company_id == company_id, FixedAsset.purchase_verification_id.isnot(None)
        )
    }
    rows = (
        db.query(Verification, TransactionLine, Account)
        .join(TransactionLine, TransactionLine.verification_id == Verification.id)
        .join(Account, Account.id == TransactionLine.account_id)
        .filter(
            Verification.company_id == company_id,
            Verification.fiscal_year_id == fiscal_year.id,
            Account.account_number >= 1200,
            Account.account_number <= 1299,
            TransactionLine.debit > 0,
        )
        .order_by(Verification.transaction_date, Verification.verification_number)
        .all()
    )
    out = []
    for verification, line, account in rows:
        if verification.id in linked or not is_asset_account(account.account_number):
            continue
        suggested = accounts_for_purchase(account.account_number)
        out.append(
            {
                "verification_id": verification.id,
                "label": f"{verification.series}{verification.verification_number}",
                "transaction_date": verification.transaction_date,
                "description": verification.description,
                "account_number": account.account_number,
                "amount": Decimal(line.debit),
                "category": suggested.key,
                "accumulated_account": suggested.accumulated_account,
            }
        )
    return out


# ---------------------------------------------------------------------------
# changes
# ---------------------------------------------------------------------------

FINANCIAL_FIELDS = (
    "category",
    "asset_account",
    "accumulated_account",
    "expense_account",
    "acquisition_date",
    "acquisition_cost",
    "residual_value",
    "useful_life_months",
    "opening_accumulated_depreciation",
    "opening_accumulated_as_of",
)


def validate(asset: FixedAsset) -> None:
    cost = Decimal(asset.acquisition_cost)
    residual = Decimal(asset.residual_value or 0)
    if cost <= 0:
        raise ValueError("Anskaffningsvärdet måste vara större än noll")
    if residual < 0 or residual >= cost:
        raise ValueError("Restvärdet måste vara noll eller mindre än anskaffningsvärdet")
    if not asset.useful_life_months or not (1 <= asset.useful_life_months <= 600):
        raise ValueError("Nyttjandetiden måste vara mellan 1 och 600 månader")
    if not (1000 <= asset.asset_account <= 1399) or not (1000 <= asset.accumulated_account <= 1399):
        raise ValueError("Tillgången och dess avskrivningar ska ligga på konton i klass 1 (1000–1399)")
    if not (7000 <= asset.expense_account <= 7999):
        raise ValueError("Avskrivningskostnaden ska ligga på ett konto i klass 7")
    opening = Decimal(asset.opening_accumulated_depreciation or 0)
    if opening < 0 or opening > cost - residual:
        raise ValueError("Ingående avskrivningar kan inte vara större än det som ska skrivas av")
    if opening > 0:
        if asset.opening_accumulated_as_of is None:
            raise ValueError("Ange per vilket datum de ingående avskrivningarna gäller")
        if asset.opening_accumulated_as_of < asset.acquisition_date:
            raise ValueError("Datumet för ingående avskrivningar ligger före anskaffningen")


def apply_category(asset: FixedAsset, category_key: str, *, keep_accounts: bool = False) -> None:
    category = CATEGORIES.get(category_key)
    if category is None:
        raise ValueError(f"Okänd typ av tillgång: {category_key}")
    asset.category = category.key
    if not keep_accounts:
        asset.asset_account = category.asset_account
        asset.accumulated_account = category.accumulated_account
        asset.expense_account = category.expense_account


def has_booked_depreciation(asset: FixedAsset) -> bool:
    return any(d.verification_id is not None or Decimal(d.amount) != 0 for d in asset.depreciations)


def fiscal_year_for_date(db: Session, company_id: int, day: date) -> FiscalYear | None:
    return (
        db.query(FiscalYear)
        .filter(FiscalYear.company_id == company_id, FiscalYear.start_date <= day, FiscalYear.end_date >= day)
        .first()
    )


def _check_depreciation_is_booked(
    db: Session, asset: FixedAsset, fiscal_year: FiscalYear, booked_before: Decimal
) -> None:
    """Refuse a disposal that would take more depreciation off 12x9 than the account holds.

    Only when the year's opening balances are final: with last year still open, its
    depreciation is booked later, by that year's closing.
    """
    previous = fiscal_year_service.previous_fiscal_year(db, fiscal_year)
    if previous is not None and not previous.is_closed:
        return
    ledger = -fiscal_year_service.closing_balances(db, fiscal_year).get(asset.accumulated_account, ZERO)
    if booked_before - ledger > KR:  # the register is in whole kronor
        raise ValueError(
            f"Enligt planen är {asset.name} avskriven med {booked_before:.0f} kr före {fiscal_year.label}, men på konto "
            f"{asset.accumulated_account} finns bara {max(ledger, ZERO):.0f} kr. Bokför de avskrivningar som saknas, "
            "eller rätta tillgången i registret, innan den säljs eller utrangeras."
        )


def undo_disposal(db: Session, verification_id: int) -> None:
    """The verification of a sale or scrapping is cancelled: the asset is held again."""
    for asset in db.query(FixedAsset).filter(FixedAsset.disposal_verification_id == verification_id).all():
        asset.disposed_date = None
        asset.disposal_amount = None
        asset.disposal_verification_id = None
        for row in [d for d in asset.depreciations if d.verification_id == verification_id]:
            asset.depreciations.remove(row)
    db.flush()


def dispose(
    db: Session,
    asset: FixedAsset,
    *,
    disposed_date: date,
    sale_amount: Decimal = ZERO,
    vat_amount: Decimal = ZERO,
    counter_account: int = 1930,
) -> Verification:
    """Sell or scrap an asset (avyttring / utrangering).

    One verification on the disposal date: the depreciation from the start of
    the year up to the month before the disposal (D 78xx), the asset and its
    accumulated depreciation out of the books (K 12x0, D 12x9), the payment
    (D 1930 or 1510, with output VAT on 2611 if the sale carries VAT), and the
    gain (K 3973) or loss (D 7973) against the book value.
    """
    if asset.disposed_date is not None:
        raise ValueError(f"{asset.name} är redan såld eller utrangerad")
    if disposed_date < asset.acquisition_date:
        raise ValueError("Avyttringen kan inte ligga före anskaffningen")
    sale_amount, vat_amount = Decimal(sale_amount), Decimal(vat_amount)
    if sale_amount < 0 or vat_amount < 0:
        raise ValueError("Belopp kan inte vara negativa")
    if (sale_amount or vat_amount) and not (1000 <= counter_account <= 2999):
        raise ValueError("Betalningen ska bokas på ett balanskonto, t.ex. 1930 eller 1510")
    fiscal_year = fiscal_year_for_date(db, asset.company_id, disposed_date)
    if fiscal_year is None:
        raise ValueError(f"Inget räkenskapsår omfattar {disposed_date.isoformat()}")
    if fiscal_year.id in _booked(asset):
        raise ValueError("Årets avskrivning för tillgången är redan bokförd i bokslutet")

    booked_before = accumulated_before(asset, fiscal_year.start_date, fiscal_year.end_date)
    _check_depreciation_is_booked(db, asset, fiscal_year, booked_before)
    asset.disposed_date = disposed_date  # depreciation stops the month before
    depreciation = max(accumulated_at(asset, fiscal_year.end_date) - booked_before, ZERO)
    cost = Decimal(asset.acquisition_cost)
    book_value = cost - booked_before - depreciation
    result = sale_amount - book_value

    what = "Försäljning" if sale_amount else "Utrangering"
    lines = [
        PostingLine(asset.expense_account, debit=depreciation, description="Avskrivning till och med avyttringen"),
        PostingLine(asset.accumulated_account, debit=booked_before, description="Ackumulerade avskrivningar"),
        PostingLine(counter_account, debit=sale_amount + vat_amount, description=what),
        PostingLine(asset.asset_account, credit=cost, description="Anskaffningsvärde"),
        PostingLine(SALES_VAT_ACCOUNT, credit=vat_amount, description="Utgående moms"),
    ]
    if result > 0:
        lines.append(PostingLine(GAIN_ACCOUNT, credit=result, description="Vinst vid avyttring"))
    elif result < 0:
        lines.append(PostingLine(LOSS_ACCOUNT, debit=-result, description="Förlust vid avyttring"))
    try:
        verification = ledger_service.post_verification(
            db,
            company_id=asset.company_id,
            fiscal_year=fiscal_year,
            series="A",
            transaction_date=disposed_date,
            description=f"{what} av {asset.name}",
            lines=lines,
        )
    except Exception:
        asset.disposed_date = None
        raise

    asset.disposal_amount = sale_amount
    asset.disposal_verification_id = verification.id
    db.add(
        FixedAssetDepreciation(
            asset_id=asset.id, fiscal_year_id=fiscal_year.id, amount=depreciation, verification_id=verification.id
        )
    )
    db.flush()
    return verification
