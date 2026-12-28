# Reknirs MCP-server

Låter en AI som Claude läsa ett företags bokföring i Reknir, svara på frågor och lägga förslag på hur något ska bokföras. MCP är den standard som Claude och andra AI-program använder för att ansluta till andra system.

**AI:n kan aldrig bokföra själv.** Den lägger förslag, och en person godkänner, ändrar eller avslår dem under **Förslag** i Reknir. Först då bokförs något. Den kan inte ändra eller ta bort något som redan är bokfört.

## Vad AI:n får veta

Först hämtar den företagets förutsättningar: aktiebolag eller enskild firma, momsregistrerat eller inte, momsperiod, kontant- eller faktureringsmetoden, räkenskapsår, låst period och deadlines. Med följer reglerna i klartext för just det företaget. Reknirs inbyggda AI-chatt använder samma underlag.

| Verktyg | Gör |
|---|---|
| `get_company_context` | Företagets förutsättningar och regler |
| `get_guide` | Arbetsgång för kvitto, leverantörsfaktura, kundfaktura, månadsavstämning och momskontroll |
| `find_similar_bookings` | Hur liknande köp har bokförts förut |
| `search_accounts`, `get_account_ledger` | Kontoplan och huvudbok för ett konto |
| `search_verifications`, `get_verification` | Verifikationer |
| `search_invoices`, `get_invoice` | Kund- och leverantörsfakturor |
| `search_contacts`, `list_expenses` | Kunder, leverantörer och utlägg |
| `get_report` | Resultat, balans, saldobalans, resultat per månad, moms och obetalda fakturor |
| `list_documents`, `get_document` | Uppladdade kvitton och fakturor, som bild och text |
| `propose_verification` | Föreslår en verifikation, till exempel ett köp med kort |
| `propose_supplier_invoice` | Föreslår en leverantörsfaktura, med ny leverantör och betalning om det behövs. Klarar köp från andra EU-länder |
| `propose_customer_invoice` | Föreslår en kundfaktura, med ny kund om det behövs |
| `propose_payment`, `propose_expense` | Föreslår betalning av en faktura, eller ett utlägg |
| `propose_reversal` | Föreslår en rättelse av något som är fel bokfört |
| `create_upload_link` | Länk för att ladda upp ett kvitto utan inloggning. Gäller en fil i 15 minuter |
| `list_proposals`, `get_proposal`, `withdraw_proposal` | Visar förslagen och varför något blev avslaget, eller drar tillbaka ett eget |

Guiderna finns också som färdiga prompter i program som stödjer det.

## Så går ett förslag till

1. AI:n läser kvittot och företagets regler och lägger ett förslag.
2. Reknir provkör det utan att spara något. Går det inte att bokföra får AI:n veta varför.
3. Du får en länk till förslaget. Där ser du kvittot bredvid konteringen, AI:ns motivering och varningar, till exempel om underlag saknas eller om köpet redan verkar vara bokfört.
4. Klicka på ett steg för att se eller ändra det i samma fönster som när du lägger in det själv.
5. **Godkänn** bokför allt i förslaget på en gång, med kvittot som underlag. **Avslå** med en orsak, så kan AI:n läsa den och göra om.

## Innan du ansluter

- **Det AI:n läser skickas till företaget bakom AI:n**, till exempel Anthropic. Det gäller även kvitton och kundnamn. En enskild firmas organisationsnummer är ett personnummer och lämnas därför utanför företagets förutsättningar, men det kan stå på fakturor och i filnamn.
- Nyckeln ger bara tillgång till de företag du väljer. Ha en nyckel per AI, så att du kan spärra den för sig.

### Skapa en nyckel

1. Öppna **Användare** i Reknir och välj **Skapa bot-konto**.
2. Välj behörighet och vilka företag nyckeln gäller. Den gäller även om nyckeln används på annat sätt än genom MCP-servern:
   - **Läsa och föreslå:** kan läsa och lägga förslag, men aldrig bokföra. Välj den här för Claude.
   - **Läsa:** kan bara läsa. AI:n visar då sina förslag i chatten.
   - **Full behörighet:** är till för egna program som ska kunna bokföra direkt. En AI behöver den inte.
3. Kopiera nyckeln. Den börjar med `rknr_` och visas bara en gång.

Spärra nyckeln på samma sida. Det gäller direkt.

## Anslut

Servern startar tillsammans med resten av Reknir (`docker compose up -d`):

| Miljö | Adress |
|---|---|
| Produktion | `APP_URL` följt av `/mcp`, till exempel `https://reknir.example.com/mcp` |
| Utveckling | `http://localhost:8090/mcp` (porten ställs in med `MCP_PORT`) |

### Claude Code

```bash
claude mcp add --transport http reknir https://reknir.example.com/mcp --header "Authorization: Bearer rknr_..."
```

### Claude på webben och i mobilen

Claude måste kunna nå Reknir från internet med HTTPS, till exempel genom Cloudflare-tunneln i [docs/CLOUDFLARE.md](../docs/CLOUDFLARE.md).

1. Öppna **Inställningar → Anslutningar** (Connectors) på claude.ai och lägg till en egen anslutning.
2. Ange adressen som slutar på `/mcp`.
3. Lägg till huvudet `Authorization` med värdet `Bearer rknr_...`.

Det är inte provat än om anslutningen med nyckel också fungerar i mobilappen.

### Kvitton

En fil som du lägger i chatten kommer inte till Reknir av sig själv. Be Claude om en uppladdningslänk och öppna den, till exempel i mobilen, där du kan fota kvittot. Claude Code kan skicka filen själv med samma länk. Du kan också lägga till filen på förslagets sida innan du godkänner.

### Ett program på samma dator

Program som startar servern själva, till exempel Claude Desktop, använder stdio. Installera med `pip install ./mcp-server` (Python 3.11 eller senare) och ange:

```json
{
  "mcpServers": {
    "reknir": {
      "command": "reknir-mcp",
      "env": {
        "REKNIR_API_URL": "https://reknir.example.com",
        "REKNIR_API_KEY": "rknr_..."
      }
    }
  }
}
```

Öppnar du Reknir på en annan adress än den i `REKNIR_API_URL`, ange den i `APP_URL`. Den används i länkarna till förslag och uppladdning.

## Prova

- "Vad gäller för mitt företag när jag bokför?"
- "Bokför kvittot som jag laddade upp i går." Svaret blir ett förslag som du godkänner i Reknir.
- "Jag har fått den här fakturan. Lägg in den."
- "Musikskolan har betalat sin faktura i dag."
- "Verifikation A12 är bokförd på fel konto. Den skulle ha varit kontorsmaterial."
- "Vilka kundfakturor är förfallna?"
- "Stäm av november med mig."

## Om det inte fungerar

| Svar | Orsak |
|---|---|
| 401 | Nyckeln saknas, är felskriven eller spärrad |
| 421 `Invalid Host header` | Adressen är inte den i `APP_URL`. Lägg till den i `MCP_ALLOWED_HOSTS`, till exempel `192.168.1.100,reknir.local` |
| 403 `Invalid Origin header` | En annan webbplats försöker nå servern |
| 503 | Reknirs backend svarar inte |

## För utvecklare

Servern är ett eget Python-paket med en egen container, eftersom MCP-paketet kräver nyare beroenden än backend. All data hämtas med Reknirs REST-API och den nyckel som följde med frågan. Servern sparar varken nycklar eller data, och reglerna för vem som får se vad finns bara i backend.

| Fil | Innehåll |
|---|---|
| `src/reknir_mcp/server.py` | Instruktioner till AI:n och registrering av verktygen |
| `src/reknir_mcp/tools.py` | Verktygen som läser |
| `src/reknir_mcp/proposals.py` | Verktygen som lägger förslag |
| `src/reknir_mcp/guides/` | Guiderna |
| `src/reknir_mcp/api.py` | Anrop till Reknir och felmeddelanden |
| `src/reknir_mcp/http.py` | Kontroll av nyckel och adress |
| `src/reknir_mcp/documents.py` | Kvitton och PDF:er till bild och text |
| `backend/app/services/ai_context_service.py` | Företagets förutsättningar och regler |
| `backend/app/services/proposal_service.py` | Provkörning, kontroller och godkännande av förslag |

Testerna kör alla verktyg mot en riktig Reknir med en egen, tom databas:

```bash
docker compose -f mcp-server/docker-compose.test.yml up --build --exit-code-from tests
docker compose -f mcp-server/docker-compose.test.yml down --volumes
```
