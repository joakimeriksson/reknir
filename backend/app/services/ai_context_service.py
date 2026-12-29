"""What an AI has to know about a company before it touches the books.

One summary for both the built-in chat and the MCP server, so they judge the
company the same way: legal form, VAT, accounting method, open period, accounts
to use, what is unpaid and which deadlines are close. ``rules`` says in plain
Swedish what those settings mean for this company, so that the AI applies the
right rule instead of picking one of several.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.company import AccountingBasis, Company, CompanyForm, VATReportingPeriod
from app.models.customer import Customer, Supplier
from app.models.default_account import DefaultAccountType
from app.models.expense import Expense, ExpenseStatus
from app.models.fiscal_year import FiscalYear
from app.models.invoice import Invoice, InvoiceStatus, PaymentStatus, SupplierInvoice
from app.services import company_forms, deadline_service, default_account_service, ledger_service, proposal_service
from app.services.account_service import BAS_ACCOUNT_NAMES

BASIS_LABELS = {
    AccountingBasis.ACCRUAL: "Faktureringsmetoden",
    AccountingBasis.CASH: "Kontantmetoden (bokslutsmetoden)",
}
VAT_PERIOD_LABELS = {
    VATReportingPeriod.MONTHLY: "varje månad",
    VATReportingPeriod.QUARTERLY: "varje kvartal",
    VATReportingPeriod.YEARLY: "en gång per räkenskapsår",
}
VAT_DEFAULTS = {
    DefaultAccountType.VAT_OUTGOING_25: "Utgående moms 25 %",
    DefaultAccountType.VAT_OUTGOING_12: "Utgående moms 12 %",
    DefaultAccountType.VAT_OUTGOING_6: "Utgående moms 6 %",
    DefaultAccountType.VAT_INCOMING_25: "Ingående moms",
}
SALES_DEFAULTS = {
    DefaultAccountType.REVENUE_25: "Försäljning 25 % moms",
    DefaultAccountType.REVENUE_12: "Försäljning 12 % moms",
    DefaultAccountType.REVENUE_6: "Försäljning 6 % moms",
}
ACCRUAL_DEFAULTS = {
    DefaultAccountType.ACCOUNTS_RECEIVABLE: "Kundfordringar",
    DefaultAccountType.ACCOUNTS_PAYABLE: "Leverantörsskulder",
}


class _Chart:
    """The accounts of the fiscal year the AI will work in."""

    def __init__(self, db: Session, fiscal_year: FiscalYear | None):
        self.names: dict[int, str] = {}
        if fiscal_year is not None:
            rows = db.query(Account.account_number, Account.name).filter(
                Account.fiscal_year_id == fiscal_year.id, Account.active.is_(True)
            )
            self.names = dict(rows.all())

    def describe(self, number: int) -> str:
        """The account with its BAS name, and whether the company's own chart differs."""
        bas_name = BAS_ACCOUNT_NAMES[number]
        name = self.names.get(number)
        if name is None:
            return f"{number} {bas_name} (kontot saknas än i kontoplanen)"
        if name.casefold() != bas_name.casefold():
            return f"{number} {bas_name} (heter ”{name}” i kontoplanen)"
        return f"{number} {bas_name}"


def _money(amount: Decimal) -> str:
    return str(Decimal(amount).quantize(Decimal("0.01")))


def _open_invoices(db: Session, model, company_id: int, today: date) -> dict:
    unpaid = (
        db.query(model.total_amount, model.paid_amount, model.due_date)
        .filter(
            model.company_id == company_id,
            model.status == InvoiceStatus.ISSUED,
            model.payment_status != PaymentStatus.PAID,
        )
        .all()
    )
    rows = [(Decimal(total) - Decimal(paid or 0), due) for total, paid, due in unpaid]
    overdue = [(amount, due) for amount, due in rows if due < today]
    drafts = db.query(model).filter(model.company_id == company_id, model.status == InvoiceStatus.DRAFT).count()
    return {
        "unpaid_count": len(rows),
        "unpaid_amount": _money(sum((a for a, _ in rows), Decimal(0))),
        "overdue_count": len(overdue),
        "overdue_amount": _money(sum((a for a, _ in overdue), Decimal(0))),
        "drafts": drafts,
    }


def _default_accounts(db: Session, company: Company, fiscal_year: FiscalYear | None) -> list[dict]:
    if fiscal_year is None:
        return []
    wanted: dict[str, str] = {}
    if company.is_vat_registered:
        wanted |= SALES_DEFAULTS | VAT_DEFAULTS
    if company.accounting_basis == AccountingBasis.ACCRUAL:
        wanted |= ACCRUAL_DEFAULTS
    out = []
    for kind, use in wanted.items():
        account = default_account_service.get_default_account(db, company.id, fiscal_year.id, kind)
        if account is not None:
            out.append({"use": use, "account_number": account.account_number, "account_name": account.name})
    return out


def _form_rules(form: CompanyForm | None, chart: _Chart) -> list[str]:
    if form == CompanyForm.LIMITED_COMPANY:
        return [
            "Bolaget är en egen juridisk person. Ägarens privata köp är aldrig bolagets kostnad.",
            f"Har ägaren betalat ett inköp åt bolaget privat är det en skuld till ägaren: kredit {chart.describe(2893)}, "
            "inte 1930. En anställds utlägg läggs in under Utlägg.",
            "Pengar från bolaget till ägaren är lön, utdelning eller återbetalning av en skuld. Fråga vad det gäller. "
            "Lån till ägaren är normalt förbjudna.",
            "Bolagsskatten bokförs i bokslutet. Betald preliminärskatt är ingen kostnad.",
        ]
    if form == CompanyForm.SOLE_TRADER:
        return [
            "Ägaren och firman är samma person. Privata köp är aldrig firmans kostnad, och ägaren kan inte få lön.",
            f"Betalar ägaren ett inköp till firman med privata pengar: debet kostnad, kredit {chart.describe(2018)}.",
            f"Tar ägaren ut pengar eller betalar något privat från firmans konto: debet {chart.describe(2013)}, "
            "aldrig ett kostnadskonto.",
            f"Ägarens egen skatt och egenavgifter som betalas från firmans konto är privata: debet {chart.describe(2012)}. "
            "Ingen inkomstskatt bokförs i firman.",
        ]
    return ["Bolagsform är inte vald. Fråga om det är aktiebolag eller enskild firma innan något om ägaren bokförs."]


def _vat_rules(company: Company) -> list[str]:
    if not company.is_vat_registered:
        return [
            "Företaget är inte momsregistrerat. Momsen på inköp får inte dras av: hela beloppet inklusive moms är "
            "kostnaden, och konto 264x används inte.",
            "Kundfakturor ska ha 0 % moms, konto 3004 Försäljning inom Sverige, momsfri och en text om att försäljningen "
            "är undantagen från moms. Moms som ändå har tagits ut på en faktura måste betalas in till Skatteverket.",
        ]
    return [
        f"Företaget är momsregistrerat och redovisar moms {VAT_PERIOD_LABELS[company.vat_reporting_period]}.",
        "Ingående moms dras av bara när underlaget visar momsen och köpet hör till en momspliktig verksamhet. "
        "Räkna aldrig fram en moms som inte står på underlaget.",
        "Köp från ett annat EU-land utan svensk moms ger omvänd betalningsskyldighet: företaget räknar själv ut svensk "
        "utgående moms (ruta 30–32) och drar av den (ruta 48). För 25 % är det debet 4515 för varor eller 4535 för "
        "tjänster, debet 2645 och kredit 2614. Utländsk moms får aldrig dras av som svensk.",
    ]


def _basis_rules(company: Company) -> list[str]:
    if company.accounting_basis == AccountingBasis.CASH:
        vat = " Momsen hör till samma period som betalningen." if company.is_vat_registered else ""
        return [
            "Kontantmetoden: intäkter och kostnader bokförs när pengarna kommer in eller går ut. Använd inte "
            f"1510 Kundfordringar eller 2440 Leverantörsskulder under året.{vat}",
            "Fakturor läggs ändå in i Reknir. Verifikationen skapas när fakturan markeras som betald, och fakturor som "
            "är obetalda vid årets slut bokförs i bokslutet.",
        ]
    return [
        "Faktureringsmetoden: en faktura bokförs på fakturadatumet mot 1510 Kundfordringar eller 2440 "
        "Leverantörsskulder. Betalningen bokförs mot samma konto och är ingen ny intäkt eller kostnad.",
        "Ett köp som betalas direkt, till exempel med kort, bokförs direkt mot kontot det betalades från.",
    ]


def _common_rules(locked: date | None) -> list[str]:
    rules = [
        "Varje verifikation ska ha lika mycket i debet som i kredit och ett underlag, till exempel ett kvitto. "
        "Saknas underlaget ska användaren få veta det.",
        "En bokförd verifikation ändras aldrig. Fel rättas genom att den vänds och en ny bokförs.",
    ]
    if locked is not None:
        rules.append(
            f"Bokföringen är låst till och med {locked.isoformat()}. Inget får bokföras på det datumet eller "
            "tidigare. Rättelser får ett senare datum."
        )
    return rules


def build(db: Session, company: Company, *, today: date | None = None) -> dict:
    today = today or date.today()
    form = company_forms.effective_form(company)
    profile = company_forms.profile_for(form)
    years = db.query(FiscalYear).filter(FiscalYear.company_id == company.id).order_by(FiscalYear.start_date).all()
    current = next((fy for fy in years if fy.start_date <= today <= fy.end_date), None)
    working_year = current or (years[-1] if years else None)
    locked = ledger_service.locked_through(db, company.id)
    chart = _Chart(db, working_year)

    attention = []
    if company.company_form is None:
        guess = f" Organisationsnumret tyder på {profile.label.lower()}." if profile else ""
        attention.append(f"Bolagsform är inte vald i Reknir.{guess}")
    if current is None:
        attention.append(f"Det finns inget räkenskapsår för {today.isoformat()}. Det måste läggas upp först.")
    if working_year is not None:
        if not chart.names:
            attention.append(f"Räkenskapsåret {working_year.label} saknar kontoplan.")
        gaps = [g for g in ledger_service.find_gaps(db, company.id, working_year.id) if not g["explanation"]]
        if gaps:
            attention.append(f"{len(gaps)} verifikationsnummer saknas utan förklaring i {working_year.label}.")
    waiting = (
        db.query(Expense)
        .filter(Expense.company_id == company.id, Expense.status.in_([ExpenseStatus.SUBMITTED, ExpenseStatus.APPROVED]))
        .count()
    )
    if waiting:
        attention.append(f"{waiting} utlägg väntar på att bli godkända eller betalda.")

    proposals = proposal_service.counts(db, company.id)["pending"]
    if proposals:
        attention.append(f"{proposals} förslag väntar på att en person godkänner dem under Förslag i Reknir.")

    deadlines = [
        d.as_dict()
        for d in deadline_service.upcoming_deadlines(db, company, today=today, horizon_days=250, include_past_days=30)
        if d.status in ("open", "past")
    ]
    sole_trader = form == CompanyForm.SOLE_TRADER
    return {
        "as_of": today.isoformat(),
        "company": {
            "id": company.id,
            "name": company.name,
            # A sole trader's number is the owner's personnummer, which the AI does not need
            "org_number": None if sole_trader else company.org_number,
            "vat_number": None if sole_trader else (company.vat_number or None),
        },
        "company_form": profile
        and {
            "form": profile.form.value,
            "label": profile.label,
            "chosen_by_user": company.company_form is not None,
            "description": profile.description,
        },
        "vat": {
            "registered": bool(company.is_vat_registered),
            "reporting_period": company.vat_reporting_period.value if company.is_vat_registered else None,
        },
        "accounting_basis": {
            "basis": company.accounting_basis.value,
            "label": BASIS_LABELS[company.accounting_basis],
        },
        "fiscal_years": [
            {
                "label": fy.label,
                "start_date": fy.start_date.isoformat(),
                "end_date": fy.end_date.isoformat(),
                "closed": bool(fy.is_closed),
                "current": fy is current,
            }
            for fy in years
        ],
        "locked_through": locked.isoformat() if locked else None,
        "first_open_date": (locked + timedelta(days=1)).isoformat() if locked else None,
        "default_accounts": _default_accounts(db, company, working_year),
        "customer_invoices": _open_invoices(db, Invoice, company.id, today),
        "supplier_invoices": _open_invoices(db, SupplierInvoice, company.id, today),
        "contacts": {
            "customers": db.query(Customer)
            .filter(Customer.company_id == company.id, Customer.active.is_(True))
            .count(),
            "suppliers": db.query(Supplier)
            .filter(Supplier.company_id == company.id, Supplier.active.is_(True))
            .count(),
        },
        "deadlines": deadlines[:6],
        "rules": [*_form_rules(form, chart), *_vat_rules(company), *_basis_rules(company), *_common_rules(locked)],
        "attention": attention,
    }
