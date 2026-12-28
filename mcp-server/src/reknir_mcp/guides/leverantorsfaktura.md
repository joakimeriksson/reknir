# Lägga in en leverantörsfaktura

En faktura som företaget har fått och ska betala, även köp från utlandet.

## Ta reda på
1. Läs fakturan: leverantör, organisationsnummer, bankgiro eller plusgiro, fakturanummer, OCR, fakturadatum, förfallodatum, rader, moms per momssats och totalbelopp. Kontrollera att raderna och momsen blir totalbeloppet.
2. Är den ställd till företaget? Om inte: säg det.
3. `search_contacts(kind="supplier")`. Finns inte leverantören ska den läggas upp först. Lista uppgifterna från fakturan.
4. `search_invoices(kind="supplier", query=fakturanumret)`. Finns fakturan redan ska den inte läggas in igen.
5. `find_similar_bookings` på leverantören, och välj konto som i guiden `bokfor-kvitto`. Raderna kan ha olika konton.

## Så bokförs den
**Faktureringsmetoden**, två händelser:
- På fakturadatumet: debet kostnad och debet ingående moms, kredit 2440 Leverantörsskulder.
- När den betalas: debet 2440, kredit 1930.

**Kontantmetoden**, en händelse: när den betalas bokförs debet kostnad och debet ingående moms, kredit 1930. Fram till dess ligger fakturan i Reknir utan verifikation.

**Inte momsregistrerat:** momsen läggs på kostnadskontot. Reknir gör det automatiskt om fakturan läggs in med den moms som står på den.

Verifikationen skapas av Reknir när fakturan registreras eller markeras som betald. Föreslå inte en egen verifikation vid sidan av fakturan, för då blir köpet bokfört två gånger.

## Förslaget
Ge användaren uppgifterna i den ordning formuläret frågar efter dem: leverantör, fakturanummer, fakturadatum, förfallodatum, OCR och en rad per konto med belopp utan moms och momssats. Visa också hur den kommer att bokföras. Är fakturadatumet låst: säg att perioden är stängd och fråga hur användaren vill göra.

## Köp från utlandet
Reknirs formulär för leverantörsfakturor klarar bara svensk moms. Föreslå därför en vanlig verifikation, och gör om beloppet till kronor med dagens kurs eller det som drogs från banken.

**Från ett annat EU-land, utan moms på fakturan** (säljaren har fått företagets momsnummer), för ett momsregistrerat företag:

| Konto | Vara | Tjänst |
|---|---|---|
| Inköpet, hela fakturabeloppet | debet 4515 | debet 4535 |
| Beräknad ingående moms, 25 % av beloppet | debet 2645 | debet 2645 |
| Utgående moms, omvänd betalningsskyldighet, 25 % | kredit 2614 | kredit 2614 |
| Betalningen eller skulden | kredit 1930 eller 2440 | kredit 1930 eller 2440 |

De två momsraderna tar ut varandra. I momsdeklarationen hamnar köpet i ruta 20 (vara) eller 21 (tjänst), och momsen i ruta 30 och 48. För varor med lägre moms i Sverige används den satsen och andra konton.

**Med utländsk moms på fakturan:** den får inte dras av i Sverige. Föreslå att användaren ber säljaren om en rättad faktura utan moms och lämnar företagets momsnummer.

**Med svensk moms på fakturan**, vilket en del utländska butiker tar ut: bokför som ett svenskt köp om säljarens svenska momsnummer (SE...) står på fakturan. Står bara ett utländskt momsnummer: be om en rättad faktura utan moms innan något dras av.

**Inte momsregistrerat:** hela beloppet är kostnad. Köper företaget mycket från andra EU-länder kan det ändå behöva redovisa moms. Be användaren kontrollera det hos Skatteverket.

**Från ett land utanför EU:** importmoms och tull ingår ofta. Fråga efter tullhandlingen och bokför inget innan momsen är utredd.
