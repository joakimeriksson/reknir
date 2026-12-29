"""The tools that propose. None of them books anything: a person approves or rejects in Reknir.

Reknir tries out every proposal before it is saved, so the answer shows exactly what will be booked, or why it
cannot be. Field names are those of Reknir's API, so that its error messages point at the right field.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import to_jsonable_python

from reknir_mcp.tools import (
    CompanyId,
    InvoiceKind,
    Limit,
    NumberYear,
    Offset,
    Tools,
    answer,
    line_rows,
    number,
    read_tool,
    tool,
)

# --- what a proposal is made of --------------------------------------------------------------------------------------

AccountNumber = Annotated[int, Field(ge=1000, le=8999, description="Kontonumret, till exempel 5410.")]
Amount = Annotated[float, Field(ge=0)]
PaidFrom = Annotated[
    int,
    Field(
        ge=1000,
        le=8999,
        description="Kontot pengarna gick från eller till. 1930 = företagets bankkonto och kort, 1910 = kontanter, "
        "2893 = ägaren privat i ett aktiebolag, 2018 = ägaren privat i en enskild firma.",
    ),
]
Reason = Annotated[
    str,
    Field(
        min_length=10,
        max_length=2000,
        description="Motivering till den som ska godkänna, i några meningar: vad det gäller, varför du valde kontona "
        "och momsen, och vad du är osäker på eller har antagit.",
    ),
]
DocumentIds = Annotated[
    list[int] | None,
    Field(
        max_length=20,
        description="document_id för kvittot eller fakturan i Reknir. Det blir underlag till verifikationen. En fil i "
        "chatten finns inte i Reknir förrän den är uppladdad, se create_upload_link.",
    ),
]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PostingRow(Part):
    account_number: AccountNumber
    debit: Annotated[Amount, Field(description="Belopp i debet, i kronor. 0 om raden är i kredit.")] = 0
    credit: Annotated[Amount, Field(description="Belopp i kredit, i kronor. 0 om raden är i debet.")] = 0
    description: Annotated[str | None, Field(description="Egen text på raden. Behövs sällan.")] = None


PostingRows = Annotated[
    list[PostingRow],
    Field(min_length=2, description="En rad per konto. Debet och kredit ska vara lika stora sammanlagt."),
]
BookingText = Annotated[
    str,
    Field(min_length=3, max_length=300, description="Verifikationens text: säljare eller kund och vad det gäller."),
]


class Contact(Part):
    name: Annotated[str, Field(min_length=1, description="Namnet som det står på fakturan.")]
    org_number: Annotated[str | None, Field(description="Organisationsnummer.")] = None
    email: Annotated[str | None, Field(description="E-postadress.")] = None
    phone: Annotated[str | None, Field(description="Telefonnummer.")] = None
    address: Annotated[str | None, Field(description="Gatuadress eller box.")] = None
    postal_code: Annotated[str | None, Field(description="Postnummer.")] = None
    city: Annotated[str | None, Field(description="Ort.")] = None
    country: Annotated[str, Field(description="Landets namn på svenska.")] = "Sverige"
    payment_terms_days: Annotated[int, Field(ge=0, le=365, description="Betalningsvillkor i dagar.")] = 30


class NewSupplier(Contact):
    bankgiro_number: Annotated[str | None, Field(description="Bankgiro, precis som det står på fakturan.")] = None
    plusgiro_number: Annotated[str | None, Field(description="Plusgiro, precis som det står på fakturan.")] = None
    iban: Annotated[str | None, Field(description="IBAN för betalning till utlandet.")] = None
    bic: Annotated[str | None, Field(description="BIC för betalning till utlandet.")] = None


class InvoiceRow(Part):
    description: Annotated[str, Field(min_length=1, max_length=500, description="Vad raden gäller.")]
    quantity: Annotated[float, Field(gt=0, description="Antal.")] = 1
    unit_price: Annotated[Amount, Field(description="Pris per styck utan moms, i kronor.")]
    vat_rate: Annotated[float, Field(ge=0, le=100, description="Momssatsen i procent: 25, 12, 6 eller 0.")]


class SupplierInvoiceRow(InvoiceRow):
    account_number: Annotated[
        int | None,
        Field(
            ge=1000,
            le=8999,
            description="Kostnadskontot, till exempel 5410. Får bara utelämnas vid köp från EU: då används 45xx.",
        ),
    ] = None


class CustomerInvoiceRow(InvoiceRow):
    unit: Annotated[str, Field(description="Enhet, till exempel st eller tim.")] = "st"
    account_number: Annotated[
        int | None,
        Field(
            ge=1000,
            le=8999,
            description="Intäktskontot. Utelämnat: företagets standardkonto för momssatsen. Behövs vid 0 % moms, till "
            "exempel 3004 för momsfri försäljning inom Sverige.",
        ),
    ] = None


class Paid(Part):
    payment_date: Annotated[date, Field(description="Dagen fakturan betalades, ÅÅÅÅ-MM-DD.")]
    account_number: PaidFrom = 1930


class Replacement(Part):
    transaction_date: Annotated[date, Field(description="Dagen för händelsen, ÅÅÅÅ-MM-DD.")]
    description: BookingText
    lines: PostingRows


# --- what the AI gets back -------------------------------------------------------------------------------------------

UPLOAD_LATER = (
    "Underlag saknas. Kommer kvittot in efteråt: dra tillbaka förslaget och lägg det igen med document_ids, eller låt "
    "användaren lägga till filen på förslagets sida i Reknir."
)
NEXT_STEP = {
    "pending": "Inget är bokfört än. Visa användaren konteringen och varningarna, och be användaren öppna förslaget i "
    "Reknir och godkänna det där. Bara en person kan godkänna.",
    "rejected": "Läs decision_note, rätta det som var fel och lägg ett nytt förslag om det fortfarande behövs.",
}


def proposal_step(step: dict) -> dict:
    lines = step.get("lines", [])
    return {
        "step": step["title"],
        "what": step["lead"],
        "verification": step.get("number") and {"number": step["number"], "fiscal_year": step.get("fiscal_year")},
        **{fact["label"]: fact["value"] for fact in step["facts"]},
        "lines": line_rows(lines) or None,
        "new_accounts": [line["account_number"] for line in lines if line["new_account"]] or None,
    }


def proposal_answer(proposal: dict, link: str | None, *, again: bool = False) -> str:
    preview, status = proposal["preview"], proposal["status"]
    waiting = status == "pending"
    next_step = [NEXT_STEP.get(status, "")]
    if waiting and proposal["needs_document"] and not proposal["has_document"]:
        next_step.append(UPLOAD_LATER)
    documents = [{"document_id": d["attachment_id"], "file": d["original_filename"]} for d in proposal["documents"]]
    boxes = [f"Ruta {b['box']} {b['label']}: {number(b['amount'])}" for b in (preview["vat"] or {}).get("boxes", [])]
    return answer(
        {
            "proposal_id": proposal["id"],
            "status": status,
            "already_proposed": again or None,
            "title": proposal["title"],
            "amount": number(proposal["amount"]),
            "steps": [proposal_step(step) for step in preview["steps"]],
            "vat_declaration": boxes or None,
            "cannot_be_booked": preview["problem"],
            "warnings": [check["text"] for check in preview["checks"] if not check["ok"]] if waiting else None,
            "notes": preview["notes"] or None,
            "documents": documents or None,
            "reason": proposal["reason"],
            "changed_by": proposal["edited_by_name"],
            "decided_by": proposal["decided_by_name"],
            "decision_note": proposal["decision_note"],
            "link": link,
            "next_step": " ".join(next_step).strip(),
        }
    )


def proposal_tool(title: str, *, repeatable: bool = True):
    """Adds something that waits for a person, and changes nothing in the books. ``repeatable``: the same call twice
    gives one proposal."""
    hints = ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=repeatable, open_world_hint=False
    )
    return tool(title, hints)


class ProposalTools(Tools):
    def _link(self, proposal_id: int) -> str | None:
        return f"{self._reknir.web_url}/proposals/{proposal_id}" if self._reknir.web_url else None

    async def _propose(
        self,
        ctx: Context,
        company_id: int | None,
        kind: str,
        reason: str,
        document_ids: list[int] | None,
        payload: dict[str, Any],
    ) -> str:
        r = self._session(ctx)
        company = await r.company(company_id)
        body = {"company_id": company["id"], "kind": kind, "reason": reason, "attachment_ids": document_ids or []}
        response = await r.response(
            "/api/proposals/", body={**body, "payload": to_jsonable_python(payload, exclude_none=True)}
        )
        proposal = response.json()
        return proposal_answer(proposal, self._link(proposal["id"]), again=response.status_code == 200)

    @proposal_tool("Föreslå verifikation")
    async def propose_verification(
        self,
        ctx: Context,
        transaction_date: Annotated[
            date, Field(description="Dagen för händelsen, till exempel då köpet betalades, ÅÅÅÅ-MM-DD.")
        ],
        description: BookingText,
        lines: PostingRows,
        reason: Reason,
        document_ids: DocumentIds = None,
        company_id: CompanyId = None,
    ) -> str:
        """Föreslå en verifikation, till exempel för ett köp som är betalt med kort. Läs guiden bokfor-kvitto först.
        Använd de andra förslagen för fakturor, betalning av fakturor, anställdas utlägg och rättelser, så att det
        inte bokförs två gånger. Inget bokförs förrän en person har godkänt förslaget i Reknir."""
        payload = {"transaction_date": transaction_date, "description": description, "lines": lines}
        return await self._propose(ctx, company_id, "verification", reason, document_ids, payload)

    @proposal_tool("Föreslå leverantörsfaktura")
    async def propose_supplier_invoice(
        self,
        ctx: Context,
        supplier_invoice_number: Annotated[
            str, Field(min_length=1, max_length=100, description="Fakturanumret som leverantören har satt.")
        ],
        invoice_date: Annotated[date, Field(description="Fakturadatum, ÅÅÅÅ-MM-DD.")],
        due_date: Annotated[date, Field(description="Förfallodatum, ÅÅÅÅ-MM-DD.")],
        lines: Annotated[
            list[SupplierInvoiceRow],
            Field(min_length=1, description="Fakturans rader. Rader med samma konto och momssats kan slås ihop."),
        ],
        total_amount: Annotated[
            float,
            Field(ge=0, description="Att betala enligt fakturan, i kronor med moms. Reknir jämför med raderna."),
        ],
        reason: Reason,
        supplier_id: Annotated[
            int | None, Field(description="supplier_id från search_contacts, om leverantören finns i registret.")
        ] = None,
        new_supplier: Annotated[
            NewSupplier | None, Field(description="Uppgifterna från fakturan, om leverantören inte finns i registret.")
        ] = None,
        ocr_number: Annotated[str | None, Field(description="OCR-nummer för betalningen.")] = None,
        vat_type: Annotated[
            Literal["domestic", "eu_goods", "eu_services"],
            Field(
                description="domestic = svensk moms eller ingen. eu_goods och eu_services = vara eller tjänst från "
                "ett annat EU-land, fakturerad utan moms: ange den svenska momssatsen på raderna, så räknar Reknir "
                "ut den omvända momsen."
            ),
        ] = "domestic",
        payment: Annotated[Paid | None, Field(description="Bara om hela fakturan redan är betald.")] = None,
        document_ids: DocumentIds = None,
        company_id: CompanyId = None,
    ) -> str:
        """Föreslå en faktura som företaget har fått, med ny leverantör och betalning i samma förslag om det behövs.
        Läs guiden leverantorsfaktura först. Gäller även köp från EU med faktura. Reknir gör verifikationerna, så
        föreslå ingen egen. Inget bokförs förrän en person har godkänt förslaget i Reknir."""
        payload = {
            "supplier_id": supplier_id,
            "new_supplier": new_supplier,
            "supplier_invoice_number": supplier_invoice_number,
            "invoice_date": invoice_date,
            "due_date": due_date,
            "ocr_number": ocr_number,
            "vat_type": vat_type,
            "lines": lines,
            "total_amount": total_amount,
            "payment": payment,
        }
        return await self._propose(ctx, company_id, "supplier_invoice", reason, document_ids, payload)

    @proposal_tool("Föreslå kundfaktura")
    async def propose_customer_invoice(
        self,
        ctx: Context,
        invoice_date: Annotated[date, Field(description="Fakturadatum, ÅÅÅÅ-MM-DD.")],
        due_date: Annotated[date, Field(description="Förfallodatum, ÅÅÅÅ-MM-DD.")],
        lines: Annotated[list[CustomerInvoiceRow], Field(min_length=1, description="Fakturans rader.")],
        reason: Reason,
        customer_id: Annotated[
            int | None, Field(description="customer_id från search_contacts, om kunden finns i registret.")
        ] = None,
        new_customer: Annotated[
            Contact | None, Field(description="Kundens uppgifter, om kunden inte finns i registret.")
        ] = None,
        reference: Annotated[str | None, Field(description="Kundens referens.")] = None,
        our_reference: Annotated[str | None, Field(description="Företagets egen kontaktperson.")] = None,
        message: Annotated[
            str | None, Field(description="Text på fakturan, till exempel varför försäljningen är momsfri.")
        ] = None,
        document_ids: DocumentIds = None,
        company_id: CompanyId = None,
    ) -> str:
        """Föreslå en faktura till en kund, med ny kund i samma förslag om det behövs. Läs guiden kundfaktura först.
        När en person har godkänt den i Reknir får den ett nummer och bokförs. Reknir skickar den inte till kunden:
        det gör användaren."""
        payload = {
            "customer_id": customer_id,
            "new_customer": new_customer,
            "invoice_date": invoice_date,
            "due_date": due_date,
            "reference": reference,
            "our_reference": our_reference,
            "message": message,
            "lines": lines,
        }
        return await self._propose(ctx, company_id, "customer_invoice", reason, document_ids, payload)

    @proposal_tool("Föreslå betalning av faktura")
    async def propose_payment(
        self,
        ctx: Context,
        kind: InvoiceKind,
        invoice_id: Annotated[int, Field(description="invoice_id från search_invoices.")],
        payment_date: Annotated[date, Field(description="Dagen pengarna kom in eller gick ut, ÅÅÅÅ-MM-DD.")],
        reason: Reason,
        amount: Annotated[
            float | None, Field(gt=0, description="Beloppet i kronor. Utelämnat: allt som är kvar att betala.")
        ] = None,
        account_number: PaidFrom = 1930,
        reference: Annotated[str | None, Field(description="Betalningens referens på kontoutdraget.")] = None,
        document_ids: DocumentIds = None,
        company_id: CompanyId = None,
    ) -> str:
        """Föreslå att en faktura som finns i Reknir är betald, helt eller delvis. Gäller både pengar in från en kund
        och pengar ut till en leverantör. Betalar inget: det gör användaren i sin bank. Inget bokförs förrän en person
        har godkänt förslaget i Reknir."""
        payload = {
            "invoice_kind": kind,
            "invoice_id": invoice_id,
            "payment_date": payment_date,
            "amount": amount,
            "account_number": account_number,
            "reference": reference,
        }
        return await self._propose(ctx, company_id, "payment", reason, document_ids, payload)

    @proposal_tool("Föreslå utlägg")
    async def propose_expense(
        self,
        ctx: Context,
        employee_name: Annotated[str, Field(min_length=1, description="Den som har betalat åt företaget.")],
        expense_date: Annotated[date, Field(description="Dagen köpet betalades, ÅÅÅÅ-MM-DD.")],
        description: Annotated[str, Field(min_length=3, max_length=300, description="Säljare och vad köpet gäller.")],
        amount: Annotated[float, Field(gt=0, description="Hela beloppet i kronor, med moms.")],
        vat_amount: Annotated[float, Field(ge=0, description="Momsen som står på kvittot, i kronor. 0 om ingen.")],
        expense_account_number: AccountNumber,
        reason: Reason,
        payable_account_number: Annotated[
            int, Field(ge=1000, le=8999, description="Skulden till personen. 2890 är det vanliga i Reknir.")
        ] = 2890,
        document_ids: DocumentIds = None,
        company_id: CompanyId = None,
    ) -> str:
        """Föreslå ett utlägg: en anställd har betalat åt företaget och ska få tillbaka pengarna. Har ägaren betalat
        privat används propose_verification mot 2893 (aktiebolag) eller 2018 (enskild firma). Inget bokförs förrän en
        person har godkänt förslaget i Reknir."""
        payload = {
            "employee_name": employee_name,
            "expense_date": expense_date,
            "description": description,
            "amount": amount,
            "vat_amount": vat_amount,
            "expense_account_number": expense_account_number,
            "payable_account_number": payable_account_number,
        }
        return await self._propose(ctx, company_id, "expense", reason, document_ids, payload)

    @proposal_tool("Föreslå rättelse")
    async def propose_reversal(
        self,
        ctx: Context,
        number: Annotated[str, Field(description="Numret på verifikationen som är fel, till exempel A12.")],
        reason: Reason,
        fiscal_year: NumberYear = None,
        replacement: Annotated[
            Replacement | None,
            Field(description="Hur det skulle ha bokförts. Utelämnat: verifikationen tas bara bort ur saldona."),
        ] = None,
        transaction_date: Annotated[
            date | None, Field(description="Rättelsens datum, i en öppen period. Utelämnat: i dag.")
        ] = None,
        document_ids: DocumentIds = None,
        company_id: CompanyId = None,
    ) -> str:
        """Föreslå att rätta en bokförd verifikation. Reknir vänder den med en ny verifikation och bokför sedan det
        rätta i replacement. Underlaget följer med. Titta på den med get_verification först. Inget bokförs förrän en
        person har godkänt förslaget i Reknir."""
        r = self._session(ctx)
        company = await r.company(company_id)
        _, _, verification_id = await r.verification(company, number, fiscal_year)
        payload = {
            "verification_id": verification_id,
            "transaction_date": transaction_date,
            "replacement": replacement,
        }
        return await self._propose(ctx, company["id"], "reversal", reason, document_ids, payload)

    @proposal_tool("Länk för att ladda upp ett kvitto", repeatable=False)
    async def create_upload_link(self, ctx: Context, company_id: CompanyId = None) -> str:
        """Skapa en länk för att få in ett kvitto eller en faktura i Reknir, från datorn eller mobilen och utan
        inloggning. Behövs för filer i chatten, eftersom de inte följer med hit. Länken gäller en fil, en gång, i 15
        minuter. Skapa en länk per fil."""
        r = self._session(ctx)
        company = await r.company(company_id)
        web_url = self._reknir.web_url
        if web_url is None:
            raise ToolError(
                "Reknirs adress är inte inställd (APP_URL), så det går inte att göra en länk. Lägg förslaget utan "
                "underlag och be användaren lägga till filen på förslagets sida i Reknir."
            )
        token = (await r.response("/api/upload-links/", body={"company_id": company["id"]})).json()["token"]
        return answer(
            {
                "company": company["name"],
                "page": f"{web_url}/upload/{token}",
                "command": f'curl -F "file=@FILEN" {web_url}/api/upload-links/{token}',
                "next_step": "Har du själv filen och kan köra kommandon: byt FILEN mot sökvägen och kör command. "
                "attachment_id i svaret är filens document_id. Annars: ge användaren länken i page, där filen väljs "
                "eller fotas. Be användaren säga till när det är klart, och hitta filen med "
                "list_documents(unused=true). Säg aldrig att underlaget finns i Reknir innan du har sett det där. "
                "PDF, JPG, PNG och GIF går bra.",
            }
        )

    @read_tool("Förslag")
    async def list_proposals(
        self,
        ctx: Context,
        status: Annotated[
            Literal["pending", "approved", "rejected", "withdrawn", "all"],
            Field(description="pending = väntar, approved = godkänt, rejected = avslaget, withdrawn = tillbakadraget."),
        ] = "pending",
        limit: Limit = 25,
        offset: Offset = 0,
        company_id: CompanyId = None,
    ) -> str:
        """Lista förslagen i Reknir, de senaste först: vad som väntar på godkännande, vad som har bokförts och varför
        något blev avslaget."""
        r = self._session(ctx)
        company = await r.company(company_id)
        found = await r.get(
            "/api/proposals/",
            company_id=company["id"],
            status=None if status == "all" else status,
            limit=limit,
            offset=offset,
        )
        total = sum(found["counts"].values()) if status == "all" else found["counts"][status]
        return answer(
            {
                "total": total,
                "proposals": [
                    {
                        "proposal_id": p["id"],
                        "status": p["status"],
                        "title": p["title"],
                        "contains": p["summary"],
                        "date": p["transaction_date"],
                        "amount": number(p["amount"]),
                        "proposed_by": p["created_by_name"],
                        "document_missing": (p["needs_document"] and not p["has_document"]) or None,
                        "verifications": p["verifications"] or None,
                        "decision_note": p["decision_note"],
                        "link": self._link(p["id"]),
                    }
                    for p in found["items"]
                ],
                "next_offset": offset + limit if total > offset + limit else None,
            }
        )

    @read_tool("Visa förslag")
    async def get_proposal(
        self,
        ctx: Context,
        proposal_id: Annotated[int, Field(description="proposal_id från list_proposals.")],
    ) -> str:
        """Hämta ett förslag med kontering, varningar och beslut. Så ser du om det är godkänt, om användaren ändrade
        något och vad som behöver rättas om det blev avslaget."""
        proposal = await self._session(ctx).get(f"/api/proposals/{proposal_id}")
        return proposal_answer(proposal, self._link(proposal_id))

    @proposal_tool("Dra tillbaka förslag")
    async def withdraw_proposal(
        self,
        ctx: Context,
        proposal_id: Annotated[int, Field(description="proposal_id från list_proposals.")],
        note: Annotated[str, Field(min_length=3, max_length=1000, description="Varför det dras tillbaka.")],
    ) -> str:
        """Dra tillbaka ett förslag som du har lagt och som ingen har beslutat om, till exempel för att det blev fel
        eller för att lägga ett nytt med underlag. Något som är bokfört rättas med propose_reversal."""
        r = self._session(ctx)
        proposal = (await r.response(f"/api/proposals/{proposal_id}/withdraw", body={"note": note})).json()
        return answer({"proposal_id": proposal_id, "status": proposal["status"], "title": proposal["title"]})
