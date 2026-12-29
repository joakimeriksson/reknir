# Bokföra ett kvitto

Ett köp som redan är betalt: med företagets kort, kontant eller med någons privata pengar.

## Ta reda på
1. Läs kvittot: säljare, datum, vad som köptes, totalbelopp, moms per momssats och hur det betalades. Ligger det i Reknir hittar du det med `list_documents(unused=true)` och läser det med `get_document`. Ligger det i chatten eller på datorn behöver det laddas upp: `create_upload_link`.
2. Se efter att det inte redan är bokfört eller föreslaget: `search_verifications` på säljaren, `search_invoices(kind="supplier")` och `list_proposals`.
3. Är det oklart vad köpet ska användas till, om det är privat eller vem som betalade: fråga.
4. `find_similar_bookings` på säljaren. Följ samma kontering om köpet är av samma slag.

## Välj kostnadskonto
Kontrollera med `search_accounts` att kontot finns. Vanliga val enligt BAS:

| Köp | Konto |
|---|---|
| Verktyg, möbler, dator, instrument och annat som används länge | 5410 Förbrukningsinventarier |
| Sådant som tar slut | 5460 Förbrukningsmaterial |
| Kontorsmaterial | 6110 |
| Programvara och IT-tjänster | 6540 |
| Resor med tåg, buss, flyg och taxi | 5800 |
| Varor som ska säljas vidare | 4000 |
| Bankavgifter (ingen moms) | 6570 |
| Affärslunch, fika med kund | 6071 eller 6072, se Representation |

5410 gäller om saken håller i högst tre år eller kostar mindre än ett halvt prisbasbelopp utan moms: 29 600 kr för 2026 och 29 800 kr för 2027. Saker som hör ihop räknas ihop. Är det dyrare är det en anläggningstillgång. Säg det, och be användaren lägga in den under Anläggningar.

## Momsen
- **Inte momsregistrerat:** ingen moms dras av. Hela beloppet är kostnad.
- **Momsregistrerat:** dra av den moms som står på kvittot, på kontot för ingående moms i `default_accounts`. Räkna aldrig fram en moms som inte står där.
- De flesta varor har 25 %. Livsmedel har 6 % sedan 1 april 2026, restaurangbesök 12 %, böcker och persontransporter 6 %. Bank, försäkring och sjukvård har ingen moms.
- Är köpet på mer än 4 000 kr med moms räcker inte ett enkelt kvitto för avdrag. Då behövs en fullständig faktura med företagets namn.
- Momsen får inte dras av när köpet är privat, gäller en bostad eller är köp av personbil.
- **Köp från ett annat land:** se avsnittet om utlandet i guiden `leverantorsfaktura`.

### Representation
Fråga vilka som var med och varför, och skriv det i texten. Lunch och middag är ingen avdragsgill kostnad i deklarationen (6072). Enklare förtäring som kaffe och bulle är det upp till 60 kr per person (6071). Ett momsregistrerat företag får dra av moms på högst 300 kr utan moms per person.

## Vem betalade
| Betalt med | Kredit |
|---|---|
| Företagets konto eller kort | 1930 |
| Kontanter ur kassan | 1910 |
| Ägarens egna pengar, aktiebolag | 2893 |
| Ägarens egna pengar, enskild firma | 2018 |
| En anställds egna pengar | Ett utlägg: `propose_expense` i stället för en verifikation |

## Förslaget
Lägg det med `propose_verification` och kvittot i `document_ids`. Datum är dagen köpet betalades. Är den dagen låst: använd `first_open_date` och skriv det riktiga datumet i texten.

Exempel, 1 250 kr varav moms 250 kr, betalt med företagets kort:

| Konto | Momsregistrerat | Inte momsregistrerat |
|---|---|---|
| 5410 Förbrukningsinventarier | debet 1 000 | debet 1 250 |
| 2640 Ingående moms | debet 250 | |
| 1930 Företagskonto | kredit 1 250 | kredit 1 250 |

Skiljer några ören läggs de på 3740 Öres- och kronutjämning. Saknas kvittot går förslaget att lägga ändå, men säg att det saknas.
