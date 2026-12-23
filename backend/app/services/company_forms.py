"""Company forms (bolagsformer) as profiles.

Code that depends on the legal form asks the profile what to do: which account
the year's result is closed against, whether income tax is booked, which tax
return is made. It never compares the form itself, so a new form (handelsbolag,
ekonomisk förening) is one more profile here.

Aktiebolag
    8999 Årets resultat is closed against 2099. On the first day of the next
    year 2099 is moved to 2098 (vinst eller förlust från föregående år), and
    after the årsstämma 2098 is split into dividend (2898) and retained
    earnings (2091). Income tax is booked (8910 / 2512) and a
    periodiseringsfond (max 25 %) is booked as a bokslutsdisposition. Tax
    return: Inkomstdeklaration 2 (INK2, INK2R, INK2S).

Enskild firma (enskild näringsidkare)
    The business is not a tax subject of its own, so no income tax is booked.
    8999 is closed against 2019, and on the first day of the next year the
    owner's accounts 2011-2019 (withdrawals, deposits, result) are moved to
    2010 Eget kapital. Periodiseringsfond (max 30 %), expansionsfond and
    räntefördelning are made only in the NE appendix, never in the books. The
    fiscal year must be the calendar year (BFL 3 kap. 1 §).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.company import Company, CompanyForm


@dataclass(frozen=True)
class CompanyFormProfile:
    form: CompanyForm
    label: str
    short_label: str

    # Year-end closing: 8999 is closed against result_account
    result_account: int
    result_account_name: str
    # On the first day of the next year the accounts in carry_accounts are moved
    # to carried_result_account
    carried_result_account: int
    carried_result_account_name: str
    carry_accounts: tuple[int, int]  # inclusive range

    # Särskild löneskatt on employees' pensions is a debt of an aktiebolag, but for
    # a sole trader it is paid with the owner's own tax ("bokföras som kostnad
    # (debet) och eget kapital (egen insättning)", Skatteverket SKV 282)
    pension_tax_account: int
    books_income_tax: bool
    periodiseringsfond_in_books: bool
    periodiseringsfond_max_rate: Decimal
    has_profit_appropriation: bool  # vinstdisposition after the årsstämma
    requires_calendar_year: bool
    follows_k2: bool  # K2 (BFNAR 2016:10); otherwise the sole trader's förenklat årsbokslut (BFNAR 2006:1)

    tax_return: str  # "INK2" | "NE"
    tax_return_label: str
    annual_report_required: bool  # årsredovisning to Bolagsverket
    annual_meeting_required: bool  # årsstämma

    description: str

    def as_dict(self) -> dict:
        return {
            "form": self.form.value,
            "label": self.label,
            "short_label": self.short_label,
            "result_account": self.result_account,
            "carried_result_account": self.carried_result_account,
            "books_income_tax": self.books_income_tax,
            "periodiseringsfond_in_books": self.periodiseringsfond_in_books,
            "periodiseringsfond_max_rate": str(self.periodiseringsfond_max_rate),
            "has_profit_appropriation": self.has_profit_appropriation,
            "requires_calendar_year": self.requires_calendar_year,
            "tax_return": self.tax_return,
            "tax_return_label": self.tax_return_label,
            "annual_report_required": self.annual_report_required,
            "annual_meeting_required": self.annual_meeting_required,
            "description": self.description,
        }


LIMITED_COMPANY = CompanyFormProfile(
    form=CompanyForm.LIMITED_COMPANY,
    label="Aktiebolag",
    short_label="AB",
    result_account=2099,
    result_account_name="Årets resultat",
    carried_result_account=2098,
    carried_result_account_name="Vinst eller förlust från föregående år",
    carry_accounts=(2099, 2099),
    pension_tax_account=2514,
    books_income_tax=True,
    periodiseringsfond_in_books=True,
    periodiseringsfond_max_rate=Decimal("0.25"),
    has_profit_appropriation=True,
    requires_calendar_year=False,
    follows_k2=True,
    tax_return="INK2",
    tax_return_label="Inkomstdeklaration 2",
    annual_report_required=True,
    annual_meeting_required=True,
    description=(
        "Bolaget betalar själv bolagsskatt, som bokförs i bokslutet. Årets resultat förs till 2099 "
        "och årsstämman beslutar om vinsten."
    ),
)

SOLE_TRADER = CompanyFormProfile(
    form=CompanyForm.SOLE_TRADER,
    label="Enskild firma",
    short_label="EF",
    result_account=2019,
    result_account_name="Årets resultat",
    carried_result_account=2010,
    carried_result_account_name="Eget kapital",
    carry_accounts=(2011, 2019),
    pension_tax_account=2018,
    books_income_tax=False,
    periodiseringsfond_in_books=False,
    periodiseringsfond_max_rate=Decimal("0.30"),
    has_profit_appropriation=False,
    requires_calendar_year=True,
    follows_k2=False,
    tax_return="NE",
    tax_return_label="NE-bilaga till Inkomstdeklaration 1",
    annual_report_required=False,
    annual_meeting_required=False,
    description=(
        "Ägaren beskattas för överskottet i sin egen deklaration (NE-bilagan). Ingen skatt bokförs "
        "i firman, och räkenskapsåret är kalenderår."
    ),
)

PROFILES: dict[CompanyForm, CompanyFormProfile] = {
    CompanyForm.LIMITED_COMPANY: LIMITED_COMPANY,
    CompanyForm.SOLE_TRADER: SOLE_TRADER,
}


def profile_for(form: CompanyForm | str | None) -> CompanyFormProfile | None:
    if form is None:
        return None
    return PROFILES.get(CompanyForm(form))


def get_profile(company: Company) -> CompanyFormProfile | None:
    """The company's profile, or None when no form has been chosen."""
    return profile_for(company.company_form)


def suggest_company_form(org_number: str | None) -> CompanyForm | None:
    """Guess the form from the organisation number, only where that is certain.

    A Swedish organisationsnummer has 2 or more as third digit; a personnummer
    has the month there (0 or 1), and a sole trader uses the owner's
    personnummer. The first digit of an organisationsnummer is the group of
    legal form, 5 being aktiebolag.
    """
    digits = "".join(ch for ch in (org_number or "") if ch.isdigit())
    if len(digits) == 12:  # personnummer written with century
        digits = digits[2:]
    if len(digits) != 10:
        return None
    if digits[2] in "01":
        return CompanyForm.SOLE_TRADER
    if digits[0] == "5":
        return CompanyForm.LIMITED_COMPANY
    return None


def owner_birth_year(org_number: str | None, today: date | None = None) -> int | None:
    """The sole trader's birth year, when the organisation number is a personnummer."""
    digits = "".join(ch for ch in (org_number or "") if ch.isdigit())
    if len(digits) == 12:
        return int(digits[:4]) if digits[4] in "01" else None
    if len(digits) != 10 or digits[2] not in "01":
        return None
    year = int(digits[:2])
    current = (today or date.today()).year
    return 1900 + year if year > current % 100 else 2000 + year


def effective_form(company: Company) -> CompanyForm | None:
    """The chosen form, or the certain guess from the organisation number."""
    if company.company_form is not None:
        return CompanyForm(company.company_form)
    return suggest_company_form(company.org_number)
