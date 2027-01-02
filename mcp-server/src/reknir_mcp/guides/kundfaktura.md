# Skapa en kundfaktura

Företaget ska ta betalt av en kund, eller en kund har betalat.

## Ta reda på
1. Vem är kunden? `search_contacts(kind="customer")`. Finns inte kunden läggs den upp i samma förslag med `new_customer`: namn, adress och för företag organisationsnummer.
2. Vad har sålts, när, hur mycket och till vilket pris? Fråga om priset är med eller utan moms.
3. `find_similar_bookings` på kunden visar vilket försäljningskonto som brukar användas.

## Momsen
- **Inte momsregistrerat:** 0 % på alla rader och konto 3004. Skriv i `message` att försäljningen är undantagen från moms.
- **Momsregistrerat:** 25 % på det mesta, 12 % på till exempel restaurangbesök och hotell, 6 % på till exempel livsmedel, böcker, konserter och persontransporter. Fråga om du inte vet.
- Undervisning, vård och en del kultur kan vara undantagna från moms. Låt användaren avgöra det. Raden har då 0 % och konto 3004.
- Säljer företaget till ett annat land gäller andra regler för momsen och för vad som ska stå på fakturan. Säg det, och be användaren kontrollera hos Skatteverket innan fakturan skickas.

## Så bokförs den
**Faktureringsmetoden**, två händelser:
- När fakturan skickas: debet 1510 Kundfordringar, kredit försäljning (3001 för 25 %) och kredit utgående moms (2611 för 25 %).
- När kunden betalar: debet 1930, kredit 1510.

**Kontantmetoden**, en händelse: när kunden betalar bokförs debet 1930, kredit försäljning och kredit utgående moms.

Verifikationen skapas av Reknir när förslaget om fakturan eller betalningen godkänns. Föreslå inte en egen verifikation vid sidan av fakturan, för då räknas intäkten två gånger.

## Förslaget
Lägg det med `propose_customer_invoice`: kund, fakturadatum, förfallodatum (kundens `payment_terms_days`) och rader med text, antal, pris utan moms och momssats. Visa netto, moms och totalt för användaren.

När förslaget godkänns får fakturan ett nummer och kan inte ändras. Blir något fel ska den krediteras. Reknir skickar den inte: användaren laddar ner den som PDF under Fakturor och skickar den till kunden.

## När kunden har betalat
Hitta fakturan med `search_invoices(kind="customer", status="unpaid")` och jämför beloppet med `left_to_pay`. Lägg det med `propose_payment` och dagen pengarna kom in. Har kunden betalat för mycket eller för lite: säg hur mycket det skiljer och fråga varför. Ange beloppet som faktiskt kom in: det som är för mycket bokför Reknir som en skuld till kunden på 2420.
