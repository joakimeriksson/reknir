# Reknirs MCP-server

Låter en AI som Claude läsa ett företags bokföring i Reknir, så att den kan svara på frågor och föreslå hur något ska bokföras. MCP är den standard som Claude och andra AI-program använder för att ansluta till andra system.

**Verktygen kan bara läsa.** De kan inte bokföra, ändra eller ta bort något.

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

Guiderna finns också som färdiga prompter i program som stödjer det.

## Innan du ansluter

- **Det AI:n läser skickas till företaget bakom AI:n**, till exempel Anthropic. Det gäller även kvitton och kundnamn. En enskild firmas organisationsnummer är ett personnummer och lämnas därför utanför företagets förutsättningar, men det kan stå på fakturor och i filnamn.
- Nyckeln ger bara tillgång till de företag du väljer. Ha en nyckel per AI, så att du kan spärra den för sig.

### Skapa en nyckel

1. Öppna **Användare** i Reknir och välj **Skapa bot-konto**.
2. Välj behörigheten **Läsa** och vilka företag nyckeln gäller. Då kan nyckeln inte heller ändra något om den används på annat sätt än genom MCP-servern.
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

En fil som du lägger i chatten kommer inte till Reknir. Ladda upp kvittot i Reknir om det ska sparas som underlag.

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

## Prova

- "Vad gäller för mitt företag när jag bokför?"
- "Hur ska jag bokföra kvittot som jag laddade upp i går?"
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
| `src/reknir_mcp/tools.py` | Verktygen |
| `src/reknir_mcp/guides/` | Guiderna |
| `src/reknir_mcp/api.py` | Anrop till Reknir och felmeddelanden |
| `src/reknir_mcp/http.py` | Kontroll av nyckel och adress |
| `src/reknir_mcp/documents.py` | Kvitton och PDF:er till bild och text |
| `backend/app/services/ai_context_service.py` | Företagets förutsättningar och regler |

Testerna kör alla verktyg mot en riktig Reknir med en egen, tom databas:

```bash
docker compose -f mcp-server/docker-compose.test.yml up --build --exit-code-from tests
docker compose -f mcp-server/docker-compose.test.yml down --volumes
```
