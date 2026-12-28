# Lägga in en leverantörsfaktura

En faktura som företaget har fått och ska betala, även köp från utlandet.

## Ta reda på
1. Läs fakturan i Reknir (`list_documents(unused=true)` och `get_document`). Ligger den i chatten eller på datorn behöver den laddas upp: `create_upload_link`. Läs av leverantör, organisationsnummer, bankgiro eller plusgiro, fakturanummer, OCR, fakturadatum, förfallodatum, rader, moms per momssats och totalbelopp. Kontrollera att raderna och momsen blir totalbeloppet.
2. Är den ställd till företaget? Om inte: säg det.
3. `search_contacts(kind="supplier")`. Finns leverantören: använd dess `supplier_id`, och säg till om bankgirot på fakturan är ett annat än i registret, för det kan vara bedrägeri. Finns den inte läggs den upp i samma förslag med `new_supplier`.
4. `search_invoices(kind="supplier", query=fakturanumret)` och `list_proposals`. Finns fakturan redan ska den inte läggas in igen.
5. `find_similar_bookings` på leverantören, och välj konto som i guiden `bokfor-kvitto`. Raderna kan ha olika konton.

## Så bokförs den
**Faktureringsmetoden**, två händelser:
- På fakturadatumet: debet kostnad och debet ingående moms, kredit 2440 Leverantörsskulder.
- När den betalas: debet 2440, kredit 1930.

**Kontantmetoden**, en händelse: när den betalas bokförs debet kostnad och debet ingående moms, kredit 1930. Fram till dess ligger fakturan i Reknir utan verifikation.

**Inte momsregistrerat:** momsen läggs på kostnadskontot. Reknir gör det automatiskt om fakturan läggs in med den moms som står på den.

Verifikationen skapas av Reknir när fakturan registreras eller markeras som betald. Föreslå inte en egen verifikation vid sidan av fakturan, för då blir köpet bokfört två gånger.

## Förslaget
Lägg det med `propose_supplier_invoice` och fakturan i `document_ids`: en rad per konto med pris utan moms och momssats, och i `total_amount` det som ska betalas enligt fakturan. Är den redan betald: fyll i `payment` i samma förslag. Betalas den senare används `propose_payment` då.

Är fakturadatumet låst: säg att perioden är stängd och fråga hur användaren vill göra.

## Köp från utlandet
Gör om beloppen till kronor, med det som drogs från banken eller Riksbankens kurs på fakturadagen. Skriv i `reason` vilken kurs du använde.

**Från ett annat EU-land, utan moms på fakturan** (säljaren har fått företagets momsnummer), för ett momsregistrerat företag: `propose_supplier_invoice` med `vat_type` `eu_goods` för varor eller `eu_services` för tjänster. Ange den momssats köpet skulle ha haft i Sverige. Reknir räknar ut momsen och bokför den:

| Konto | Vara | Tjänst |
|---|---|---|
| Inköpet, hela fakturabeloppet | debet 4515 | debet 4535 |
| Beräknad ingående moms, 25 % av beloppet | debet 2645 | debet 2645 |
| Utgående moms, omvänd betalningsskyldighet, 25 % | kredit 2614 | kredit 2614 |
| Betalningen eller skulden | kredit 1930 eller 2440 | kredit 1930 eller 2440 |

De två momsraderna tar ut varandra. I momsdeklarationen hamnar köpet i ruta 20 (vara) eller 21 (tjänst), och momsen i ruta 30 och 48. Anger du ett annat kostnadskonto, till exempel 5410, hamnar kostnaden där. Reknir bokför då också beloppet på 4515 eller 4535 och drar bort det på 4598, så att det kommer med i rätt ruta.

**Med utländsk moms på fakturan:** den får inte dras av i Sverige. Föreslå att användaren ber säljaren om en rättad faktura utan moms och lämnar företagets momsnummer.

**Med svensk moms på fakturan**, vilket en del utländska butiker tar ut: bokför som ett svenskt köp om säljarens svenska momsnummer (SE...) står på fakturan. Står bara ett utländskt momsnummer: be om en rättad faktura utan moms innan något dras av.

**Inte momsregistrerat:** hela beloppet är kostnad. Den som köper tjänster till verksamheten från ett annat EU-land ska momsregistrera sig, och det kan också gälla den som köper mycket varor. Be användaren kontrollera det hos Skatteverket.

**Från ett land utanför EU:** importmoms och tull ingår ofta. Reknir räknar inte ut momsen för sådana köp. Fråga efter tullhandlingen och föreslå inget innan momsen är utredd.
