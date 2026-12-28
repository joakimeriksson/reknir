# Kontrollera momsen

Gå igenom momsen för en period innan momsdeklarationen lämnas.

**Inte momsregistrerat:** ingen deklaration ska lämnas. Kontrollera bara med `search_accounts("26", in_use=true)` att inget står på momskonton. Gör det det, har moms dragits av eller tagits ut av misstag.

## Momsregistrerat
1. **Perioden.** `get_report("vat")` tar den senaste avslutade perioden. Sista dagen för att lämna och betala står under `deadlines` i `get_company_context`.
2. **Varningarna.** `warnings` och `accounts_outside_the_declaration` ska vara utredda. Det senare är konton som Reknir inte vet vilken ruta de hör till.
3. **Försäljningen.** Ruta 10 ska vara 25 % av den försäljning i ruta 05 som har 25 % moms, ruta 11 12 % och ruta 12 6 %. Stämmer det inte är någon försäljning bokförd med fel moms.
4. **Inköpen.** Ruta 48 är momsen som dras av. Se igenom posterna med `get_account_ledger` på kontot för ingående moms. Titta särskilt efter:
   - moms på representation över 300 kr per person, på köp av personbil och på privata köp
   - utländsk moms, som inte får dras av i Sverige
   - köp utan underlag: `search_verifications(account_number=2640, without_document=true)`
5. **Köp från andra EU-länder.** Står något i ruta 20 eller 21 ska det också finnas moms i ruta 30, 31 eller 32, och samma belopp i ruta 48.
6. **Rätt period.** Med faktureringsmetoden hör momsen till fakturans datum, med kontantmetoden till dagen den betalades.
7. **Allt med?** Finns det kvitton som ligger kvar i `list_documents(unused=true)`, fakturor som är utkast eller förslag som väntar i `list_proposals`?

## Redovisa
Visa rutorna med belopp, vad som ska betalas eller fås tillbaka och sista dag. Lista det som bör rättas först, och lägg förslag på rättelserna med `propose_reversal` när användaren har sagt ja.

Användaren gör resten i Reknir: filen till Skatteverket finns under Rapporter, sedan bokförs momsredovisningen och perioden låses. Är något fel i en period som redan är deklarerad ska en ny deklaration lämnas för hela den perioden, och perioden låses aldrig upp för att ändra i efterhand.
