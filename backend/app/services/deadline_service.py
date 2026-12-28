"""Statutory deadlines computed from the company's settings — nothing is downloaded.

VAT (momsdeklaration) per month or quarter: due on the 12th of the second month
after the period, but the 17th in January and August. Monthly filers above
40 million kr (the 26th of the next month) are not modelled: Reknir companies are
small. A date on a Saturday, Sunday, public holiday, midsommarafton, julafton or
nyårsafton moves to the next working day (Skatteförfarandelagen 2 kap. 4 §).

VAT once a year: the period is the fiscal year. The due date depends on the
company form and on whether the company has traded with other EU countries:
- Enskild firma: 12 May the year after, or 26 February with EU trade.
- Aktiebolag: 12 Dec / 17 Jan / 12 Apr / 17 Aug depending on the month the fiscal
  year ends (Jan–Apr / May–Jun / Jul–Aug / Sep–Dec, filed digitally), or with EU
  trade the 26th (in December the 27th) of the second month after the year.
https://www.skatteverket.se/foretag/moms/deklareramoms/narskajagdeklareramoms.4.6d02084411db6e252fe80008988.html

Annual, depending on the company form (see company_forms; a company without a
chosen form is judged from its organisation number):
- Aktiebolag
  - INK2 income tax return: 1 Dec / 15 Jan / 1 Apr / 1 Aug depending on the
    month the fiscal year ends (Jan–Apr / May–Jun / Jul–Aug / Sep–Dec), as listed
    by Skatteverket. These are for electronic filing, which is what the SRU files
    are for: one month after the law's own dates (Skatteförfarandelagen 32 kap. 2 §).
  - Årsredovisning to Bolagsverket: 7 months after the fiscal year end.
  - Årsstämma: within 6 months after the fiscal year end.
- Enskild firma: Inkomstdeklaration 1 with the NE appendix, 2 May the year
  after the (calendar) fiscal year.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.company import Company, CompanyForm, VATReportingPeriod
from app.models.fiscal_year import FiscalYear
from app.models.verification import TransactionLine, Verification
from app.services import company_forms, ledger_service
from app.services.vat_report_service import box_for_account

# Boxes in the momsdeklaration for trade with other EU countries
EU_TRADE_BOXES = {"20", "21", "35", "37", "38", "39"}


@dataclass
class Deadline:
    kind: str  # vat | ink2 | ne | annual_report | annual_meeting
    title: str
    period_start: date | None
    period_end: date | None
    due: date
    status: str  # open | locked | past | done
    days_left: int
    note: str | None = None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "title": self.title,
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "due": self.due.isoformat(),
            "status": self.status,
            "days_left": self.days_left,
            "note": self.note,
        }


# ---------------------------------------------------------------------------
# Swedish holidays
# ---------------------------------------------------------------------------


def _easter(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    length = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * length) // 451
    month, day = divmod(h + length - 7 * m + 114, 31)
    return date(year, month, day + 1)


def swedish_non_working_days(year: int) -> set[date]:
    """Public holidays plus the eves Skatteverket treats as holidays."""
    easter = _easter(year)
    days = {
        date(year, 1, 1),
        date(year, 1, 6),
        easter - timedelta(days=2),  # långfredagen
        easter + timedelta(days=1),  # annandag påsk
        date(year, 5, 1),
        easter + timedelta(days=39),  # Kristi himmelsfärdsdag
        date(year, 6, 6),
        date(year, 12, 24),
        date(year, 12, 25),
        date(year, 12, 26),
        date(year, 12, 31),
    }
    # midsommarafton: Friday between 19 and 25 June; midsommardagen the Saturday after
    d = date(year, 6, 19)
    while d.weekday() != 4:
        d += timedelta(days=1)
    days.update({d, d + timedelta(days=1)})
    # alla helgons dag: Saturday between 31 Oct and 6 Nov
    d = date(year, 10, 31)
    while d.weekday() != 5:
        d += timedelta(days=1)
    days.add(d)
    return days


def next_working_day(d: date) -> date:
    holidays = swedish_non_working_days(d.year) | swedish_non_working_days(d.year + 1)
    while d.weekday() >= 5 or d in holidays:
        d += timedelta(days=1)
    return d


# ---------------------------------------------------------------------------
# VAT
# ---------------------------------------------------------------------------


def _add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    return date(year, month, 1)


def vat_due_date(period_end: date) -> date:
    """Declaration and payment date for a month or quarter ending on ``period_end``."""
    due = _add_months(period_end, 2)
    return next_working_day(due.replace(day=17 if due.month in (1, 8) else 12))


def yearly_vat_due_date(form: CompanyForm | None, year_end: date, eu_trade: bool) -> date:
    """Declaration and payment date when VAT is reported once a year.

    Without a known company form it is the earliest date that can apply.
    """
    if form == CompanyForm.SOLE_TRADER and not eu_trade:
        due = date(year_end.year + 1, 5, 12)
    elif form == CompanyForm.LIMITED_COMPANY and not eu_trade:
        if year_end.month <= 4:
            due = date(year_end.year, 12, 12)
        elif year_end.month <= 6:
            due = date(year_end.year + 1, 1, 17)
        elif year_end.month <= 8:
            due = date(year_end.year + 1, 4, 12)
        else:
            due = date(year_end.year + 1, 8, 17)
    else:
        due = _add_months(year_end, 2)
        due = due.replace(day=27 if due.month == 12 else 26)
    return next_working_day(due)


def has_eu_trade(db: Session, company_id: int, start: date, end: date) -> bool:
    """Whether anything is booked on an account for trade with other EU countries."""
    used = (
        db.query(Account.account_number)
        .join(TransactionLine, TransactionLine.account_id == Account.id)
        .join(Verification, Verification.id == TransactionLine.verification_id)
        .filter(Verification.company_id == company_id, Verification.transaction_date.between(start, end))
        .distinct()
    )
    return any(box_for_account(number) in EU_TRADE_BOXES for (number,) in used)


def vat_periods(db: Session, company: Company, year: int) -> list[tuple[str, date, date]]:
    """The VAT periods that end in ``year``. Once a year means per fiscal year."""
    if company.vat_reporting_period == VATReportingPeriod.MONTHLY:
        out = []
        for m in range(1, 13):
            start = date(year, m, 1)
            end = _add_months(start, 1) - timedelta(days=1)
            out.append((f"{year}-{m:02d}", start, end))
        return out
    if company.vat_reporting_period == VATReportingPeriod.QUARTERLY:
        return [
            (f"{year} Q{q}", date(year, 3 * q - 2, 1), _add_months(date(year, 3 * q - 2, 1), 3) - timedelta(days=1))
            for q in range(1, 5)
        ]
    fiscal_years = db.query(FiscalYear).filter(
        FiscalYear.company_id == company.id, FiscalYear.end_date.between(date(year, 1, 1), date(year, 12, 31))
    )
    return [(fy.label, fy.start_date, fy.end_date) for fy in fiscal_years.order_by(FiscalYear.start_date)]


def _vat_deadline(db: Session, company: Company, start: date, end: date) -> tuple[date, str | None]:
    """The due date, and what the user has to know about it."""
    if company.vat_reporting_period != VATReportingPeriod.YEARLY:
        return vat_due_date(end), None
    form = company_forms.effective_form(company)
    early = yearly_vat_due_date(None, end, True)
    if has_eu_trade(db, company.id, start, end):
        return early, "Det tidigare datumet gäller eftersom företaget har handlat med andra EU-länder."
    if form is None:
        return early, "Välj bolagsform i inställningarna. Datumet kan vara senare."
    return (
        yearly_vat_due_date(form, end, False),
        f"Har företaget handlat med andra EU-länder är sista dagen {early.isoformat()}.",
    )


# ---------------------------------------------------------------------------
# annual
# ---------------------------------------------------------------------------


def ink2_due_date(fy_end: date) -> date:
    m = fy_end.month
    if m <= 4:
        due = date(fy_end.year, 12, 1)
    elif m <= 6:
        due = date(fy_end.year + 1, 1, 15)
    elif m <= 8:
        due = date(fy_end.year + 1, 4, 1)
    else:
        due = date(fy_end.year + 1, 8, 1)
    return next_working_day(due)


def ne_due_date(fy_end: date) -> date:
    """Inkomstdeklaration 1 (with the NE appendix) is due 2 May the year after."""
    return next_working_day(date(fy_end.year + 1, 5, 2))


def _annual_deadlines(form: CompanyForm | None, fy: FiscalYear) -> list[tuple[str, str, date]]:
    end = fy.end_date
    if form == CompanyForm.LIMITED_COMPANY:
        return [
            ("ink2", f"Inkomstdeklaration 2 för {fy.label} (elektroniskt)", ink2_due_date(end)),
            (
                "annual_report",
                f"Årsredovisning {fy.label} till Bolagsverket",
                next_working_day(_add_months(end + timedelta(days=1), 7) - timedelta(days=1)),
            ),
            (
                "annual_meeting",
                f"Årsstämma för {fy.label}",
                next_working_day(_add_months(end + timedelta(days=1), 6) - timedelta(days=1)),
            ),
        ]
    if form == CompanyForm.SOLE_TRADER:
        return [("ne", f"Inkomstdeklaration 1 med NE-bilaga för {fy.label}", ne_due_date(end))]
    return []


def annual_deadlines(
    db: Session, company: Company, fiscal_year: FiscalYear, *, today: date | None = None
) -> list[Deadline]:
    """The year's tax return, annual report and annual meeting. A deadline is done
    once the year-end closing marks it: the return or the report as filed, the
    meeting by its booked appropriation."""
    from app.models.year_end_closing import ClosingStatus, YearEndClosing

    today = today or date.today()
    form = company_forms.effective_form(company)
    closing = db.query(YearEndClosing).filter(YearEndClosing.fiscal_year_id == fiscal_year.id).first()
    out = []
    for kind, title, due in _annual_deadlines(form, fiscal_year):
        done = closing is not None and (
            (kind in ("ink2", "ne") and closing.declaration_filed_on is not None)
            or (kind == "annual_report" and closing.annual_report_filed_on is not None)
            or (kind == "annual_meeting" and closing.appropriation_verification_id is not None)
        )
        if done:
            status = "done"
        elif fiscal_year.is_closed and (closing is None or closing.status != ClosingStatus.COMPLETED):
            # closed outside Reknir: the filings are followed up there, not here
            status = "locked"
        else:
            status = "past" if due < today else "open"
        out.append(
            Deadline(
                kind=kind,
                title=title,
                period_start=fiscal_year.start_date,
                period_end=fiscal_year.end_date,
                due=due,
                status=status,
                days_left=(due - today).days,
            )
        )
    return out


# ---------------------------------------------------------------------------
# public
# ---------------------------------------------------------------------------


def upcoming_deadlines(
    db: Session, company: Company, *, today: date | None = None, horizon_days: int = 400, include_past_days: int = 90
) -> list[Deadline]:
    """Deadlines from ``include_past_days`` ago to ``horizon_days`` ahead, soonest first."""
    today = today or date.today()
    locked = ledger_service.locked_through(db, company.id)
    items: list[Deadline] = []

    def status_for(period_end: date | None, due: date) -> str:
        if period_end is not None and locked is not None and period_end <= locked:
            return "locked"
        return "past" if due < today else "open"

    for year in (today.year - 1, today.year, today.year + 1):
        if company.is_vat_registered is False:
            break
        for name, start, end in vat_periods(db, company, year):
            due, note = _vat_deadline(db, company, start, end)
            items.append(
                Deadline(
                    kind="vat",
                    title=f"Momsdeklaration {name}",
                    period_start=start,
                    period_end=end,
                    due=due,
                    status=status_for(end, due),
                    days_left=(due - today).days,
                    note=note,
                )
            )

    fiscal_years = db.query(FiscalYear).filter(FiscalYear.company_id == company.id).all()
    for fy in fiscal_years:
        items.extend(annual_deadlines(db, company, fy, today=today))

    window_start = today - timedelta(days=include_past_days)
    window_end = today + timedelta(days=horizon_days)
    items = [d for d in items if window_start <= d.due <= window_end]
    items.sort(key=lambda d: d.due)
    return items
