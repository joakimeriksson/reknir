# Stämma av månaden

Kontrollera att bokföringen för en månad är hel och stämmer innan den räknas som klar.

Gå igenom allt och redovisa sedan i tre delar: **stämmer**, **behöver rättas** och **behöver svar från användaren**. Visa nummer, datum och belopp för varje sak som ska åtgärdas.

1. **Förutsättningar.** `get_company_context`: är månaden låst, och finns det något under `attention`? Saknade verifikationsnummer ska förklaras i Reknir. Förslag som väntar (`list_proposals`) är inte bokförda än och syns inte i siffrorna.
2. **Banken.** `get_account_ledger(1930)` för månaden. Be om saldot enligt kontoutdraget sista dagen och jämför med `closing_balance`. Skiljer det: gå igenom rad för rad med utdraget och leta efter det som saknas, är dubbelt eller har fel belopp. Gör likadant med andra konton på 19xx som används.
3. **Skattekontot**, om 1630 används: jämför med saldot hos Skatteverket.
4. **Underlag.** `search_verifications(without_document=true)` för månaden. Köp ska ha kvitto eller faktura. Betalningar av fakturor och egna överföringar kan hänvisa till det som redan finns.
5. **Kvitton som ligger kvar.** `list_documents(unused=true)`: finns de redan bokförda, eller är de glömda?
6. **Kundfakturor.** `search_invoices(kind="customer", status="overdue")`: vilka behöver en påminnelse? Med faktureringsmetoden ska summan i `customer_aging` vara lika med saldot på 1510.
7. **Leverantörsfakturor.** Samma sak med `supplier_aging` och 2440. Vilka ska betalas snart?
8. **Utlägg.** `list_expenses(status="approved")` är godkända men inte utbetalda.
9. **Ägaren.** Aktiebolag: vad är bolaget skyldigt ägaren på 2893? Ett positivt saldo betyder att ägaren är skyldig bolaget pengar, och det ska användaren få veta direkt. Enskild firma: är något privat bokfört som kostnad, eller tvärtom?
10. **Rimligheten.** `get_report("monthly_result")`: sticker månaden ut mot de andra? Saknas något som brukar komma varje månad, till exempel hyra, telefon eller försäkring?

Lägg förslag på det som ska åtgärdas när användaren har sagt ja: `propose_verification` för det som saknas och `propose_reversal` för det som är fel bokfört.

Är företaget momsregistrerat och perioden slut: fortsätt med guiden `momskontroll`.
