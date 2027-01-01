# Bookkeeping rules (Bokföringslagen) in Reknir

What Reknir enforces, where, and how to work with it. Added October 2026; the
year-end closing (section 8) was added in December 2026.

## 1. Posted verifications are immutable

`PATCH /api/verifications/{id}` is refused in production (`DEBUG=False`). A
mistake is corrected with a **reversal** (ändringsverifikation):

    POST /api/verifications/{id}/reverse   {"transaction_date": "2026-04-02", "description": "..."}

The reversal gets the next number in the same series, swaps debit and credit on
the same accounts, and both verifications point at each other
(`reverses_verification_id` / `reversed_by_verification_id`). A verification can
be reversed once. In the UI: verification page → **Skapa rättelse (vändning)**.
Deleting verifications remains possible only with `DEBUG=True`.

## 2. Verification numbers restart every fiscal year

Numbering is sequential per company, series **and fiscal year**
(`ledger_service.next_verification_number`). This matches BFNAR 2013:2 and the
way SIE files and other programs (Bokio, Fortnox) number vouchers.

## 3. Period locks

    GET  /api/companies/{id}/period-locks
    POST /api/companies/{id}/period-locks   {"locked_through": "2026-03-31", "note": "Moms Q1 deklarerad"}

Nothing can be posted with a transaction date on or before `locked_through`:
manual verifications, invoice and payment postings, expenses and reversals all
check `ledger_service.assert_period_open` and answer 403. Locking also sets
`locked=true` on the verifications up to that date. This call only moves the lock
forward; every lock is kept as history. In the UI: **Rapporter → Momsrapport → Lås
perioden** (pre-filled with the period's last day) and **Företagsinställningar → Räkenskapsår**.

An administrator can move the lock back when a correction must be dated in a locked
period, for example in a year that was reopened:

    POST /api/companies/{id}/period-locks/move-back   {"locked_through": "2024-12-31", "reason": "..."}

It is a new row with the reason, so the history shows both. Closed years stay closed.
A correction that changes declared VAT needs a new VAT return.

Underlag stays too. A file cannot be taken off a verification in a locked period or a
closed year, nor off the expense or invoice it books. In a locked period files can still
be added. The PDF of an issued customer invoice can never be taken off.

There is one exception: the year-end closing. Its entries are dated the last day of
a fiscal year, and their reversals the first day of the next. They pass a lock on
those two days only (`assert_period_open(..., year_end=True)`). The lock protects
declared VAT, and these entries never touch VAT. The cash method's unpaid invoices
do touch VAT, so they get no exception: they must be booked before the last VAT
period of the year is declared.

## 4. Gaps in a series are detected and explained

    GET  /api/verifications/gaps?company_id=&fiscal_year_id=
    POST /api/verifications/gaps/explain   {"company_id", "fiscal_year_id", "series", "verification_number", "explanation"}

The dashboard shows unexplained gaps with an inline field for the explanation
(`verification_gap_explanations`). Explained gaps disappear from the dashboard
but stay queryable.

## 5. Audit log (behandlingshistorik)

Every insert, update and delete on bookkeeping tables (verifications, invoices,
payments, expenses, accounts, customers, suppliers, company, fiscal years,
templates, default accounts, period locks, gap explanations, users and access)
is written to `audit_log` by SQLAlchemy mapper events in the same transaction,
with the acting user's email (set per request by the auth dependency) and, for
updates, the old and new value of each changed field. Bulk operations (archive
import, restore) write a single summary entry instead.

    GET /api/audit-log/?company_id=&table_name=&record_id=&limit=

Shown on each verification page (**Historik**) and under **Företagsinställningar →
Historik**. The log, the period locks, the gap explanations and the
reversal links are all part of the portable archive, so a restore keeps them.

Proposals from an AI (`/api/proposals`) are not bookkeeping until a person approves
them. The approval is logged in the name of that person, together with the
proposal's number and who made it. API keys can never approve, whatever their
access level. The proposal is kept, with what the AI suggested, what was
approved and who decided.

## 6. Reports added

- **Åldersanalys** (`GET /api/reports/aging?kind=customer|supplier&as_of=`):
  open invoices bucketed by days overdue, per counterpart and per invoice.
- **Kassaflödesanalys** (`GET /api/reports/cash-flow?fiscal_year_id=`):
  monthly movements on 19xx accounts, direct method, grouped by what they were
  posted against (sales, purchases, personnel, VAT and tax, financing, investments).

Both under **Rapporter**.

## 7. Deadlines

    GET /api/companies/{id}/deadlines

Computed from the company's VAT period, company form and fiscal years. Nothing
is downloaded.

- VAT per month or quarter: the 12th of the second month after the period, but
  the 17th in January and August.
- VAT once a year: the period is the fiscal year. Enskild firma 12 May the year
  after. Aktiebolag 12 December, 17 January, 12 April or 17 August, depending on
  the month the year ends (filed digitally). If anything is booked on an account
  for trade with other EU countries, it is the 26th of the second month after
  the year (the 27th in December).
- All dates move past weekends, public holidays and the eves Skatteverket
  treats as holidays.
- Aktiebolag: the INK2 return, the årsredovisning to Bolagsverket (7 months
  after year end) and the årsstämma (6 months).
- Enskild firma: Inkomstdeklaration 1 with the NE appendix (2 May).

A company without a chosen form is judged from its organisation number. The
dashboard shows each deadline with the days left. A VAT deadline turns green
once its period is locked. An annual deadline turns green once the year-end
closing marks it done: the return or the annual report as filed, the meeting
by its booked vinstdisposition.

## 8. Year-end closing (bokslut)

    GET  /api/fiscal-years/{id}/closing
    POST /api/fiscal-years/{id}/closing/complete   {"confirm": true}
    POST /api/fiscal-years/{id}/closing/reopen     {"reason": "..."}   (admin)
    POST /api/fiscal-years/{id}/mark-closed        {"note": "..."}

A guide under **Bokslut** for aktiebolag and enskild firma. The steps and the
entries are described in `docs/CLAUDE.md`, section 15. What it enforces:

- **Nothing is booked until the closing is completed.** Completing it is one
  transaction, and if any part fails nothing is kept. It books the closing
  verifications, dated the last day of the year in their own series (normally
  B). It closes the year (`is_closed`), locks every verification in it and
  locks the period through the last day. It creates the next year if needed,
  sets its opening balances from this year's closing balances and books the
  first day's entries. It ends by checking that next year's IB equals this
  year's UB.
- **Completing is refused** while a blocking check fails, while a warning is not
  acknowledged with a note, or while the checklist has open items. The blocking
  checks are: the year has not ended, the company form is missing, a sole
  trader's year is not the calendar year, the previous year is open, an IB
  differs from the previous UB, there are unexplained gaps or unbalanced
  verifications, the result is already booked by hand, a bank or cash balance is
  not reconciled with its statement, the cash method's unpaid invoices are not
  booked, or the next year is closed.
- **A closed year is read-only.** New verifications, account changes and SIE4
  import are refused. Once the closing manages a year, `PATCH
  /api/fiscal-years/{id}` cannot change `is_closed`; the year is opened and
  closed under Bokslut. A year closed by a completed closing cannot be deleted.
- **Reopening** needs an admin and a reason. Every closing verification, in
  both years, is undone with a reversal (section 1), the closing's period lock
  is removed and next year's opening balances follow. Reopening is refused once
  the tax return or the annual report is marked as filed, once the
  vinstdisposition is booked, or while the next year is closed. After that, a
  mistake is corrected in the next year's books or with a correction to
  Skatteverket. Only an admin can remove the mark that a return or report was filed.
- A year whose bokslut was made in another program (an imported year) is marked
  as closed with `mark-closed`. An admin opens it again with `closing/reopen`.
- Every step is logged in `year_end_closing_events`: started, completed,
  reopened with its reason, closed elsewhere, filed, cash method entries and
  vinstdisposition. Changes are also in the audit log. The closings, with their
  adjustments, reconciliations, checklist and events, and the fixed asset
  register are part of the portable archive.

- The signed årsredovisning, the filed tax return, year-end statements and
  minutes can be saved on the fiscal year, also after it is closed. Only an
  admin can take one off a closed year. Both are logged, and the documents are
  part of the portable archive. A year with documents or verifications cannot
  be deleted.

## Still by convention, not enforced

- 7-year retention of attachments in an open period: a file can be taken off a
  verification (this is not logged) and then be deleted (this is).
- Filing: Reknir writes the SRU files for the tax return but does not submit
  them. A return or annual report counts as filed when the user marks it so.
- The årsredovisning (K2) is made outside Reknir for now. Rapporter has the
  balance sheet and income statement it is based on.
