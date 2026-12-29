# Reknirs MCP-server

Låter en AI läsa ett företags bokföring i Reknir, svara på frågor och lägga förslag på hur något ska bokföras. MCP är en öppen standard som AI-program använder för att ansluta till andra system. Servern är inte gjord för ett visst program: Claude, ChatGPT, Codex, Gemini och andra ansluter på samma sätt, genom att logga in eller med en nyckel.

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

- **Det AI:n läser skickas till företaget bakom AI:n**, till exempel Anthropic, OpenAI eller Google. Det gäller även kvitton och kundnamn. En enskild firmas organisationsnummer är ett personnummer och lämnas därför utanför företagets förutsättningar, men det kan stå på fakturor och i filnamn.
- AI:n får bara tillgång till de företag du väljer.
- Bara en administratör i Reknir kan ansluta ett program.

### Logga in eller använda en nyckel

| | Logga in (OAuth) | Nyckel |
|---|---|---|
| Så går det till | Programmet öppnar en sida i Reknir. Du loggar in som vanligt, väljer företag och behörighet och trycker på **Tillåt** | Du skapar en nyckel i Reknir och klistrar in den i programmet |
| Kräver | Att en administratör har slagit på det, och att `APP_URL` är en adress med `https` | Ingenting särskilt |
| Passar | De flesta. ChatGPT på webben och Gemini-appen kan bara ansluta så | Egna skript, program utan inloggning och Reknir utan `https` |

**Inloggningen är avstängd från början.** Slå på **Låt AI-program logga in** under **Användare**. Stänger du av den igen slutar programmen som har loggat in att fungera direkt, tills du slår på den på nytt. Nycklar påverkas inte.

Du loggar in med ditt konto i Reknir. Det har inget med ditt konto hos OpenAI, Google eller Anthropic att göra, och de får aldrig se lösenordet.

Titta på adressen på sidan innan du trycker på **Tillåt**. Vem som helst kan kalla sitt program ChatGPT, men svaret till det riktiga går till `chatgpt.com`. För Claude är det `claude.ai`, och för Gemini-appen `oauth-redirect.googleusercontent.com`.

Programmet hamnar under **Användare** bland bot-kontona. Där kan du ändra vad det får göra, eller stänga av det. Det gäller direkt. Används det inte på 90 dagar måste du logga in på nytt.

### Skapa en nyckel

Ha en nyckel per AI, så att du kan spärra den för sig.

1. Öppna **Användare** i Reknir och välj **Skapa bot-konto**.
2. Välj behörighet och vilka företag nyckeln gäller. Den gäller även om nyckeln används på annat sätt än genom MCP-servern:
   - **Läsa och föreslå:** kan läsa och lägga förslag, men aldrig bokföra. Välj den här för en AI.
   - **Läsa:** kan bara läsa. AI:n visar då sina förslag i chatten.
   - **Full behörighet:** är till för egna program som ska kunna bokföra direkt. En AI behöver den inte.
3. Kopiera nyckeln. Den börjar med `rknr_` och visas bara en gång.

Spärra nyckeln på samma sida. Det gäller direkt.

## Anslut

Det finns två sätt:

- **På din egen dator:** programmet startar MCP-servern själv. Det behövs ingen extra container på Reknirs server. Passar den som använder till exempel Claude Desktop. Se [Claude Desktop](#claude-desktop).
- **Över nätet:** MCP-servern körs som en container bredvid Reknir. Det behövs för program på webben och i mobilen.

I produktion är containern avstängd från början. Slå på den i `.env` och kör `docker compose up -d --build`:

```bash
# Tillsammans med Cloudflare-tunneln: COMPOSE_PROFILES=tunnel,mcp
COMPOSE_PROFILES=mcp
```

I utvecklingsmiljön startar den alltid. Adressen är:

| Miljö | Adress |
|---|---|
| Produktion | `APP_URL` följt av `/mcp`, till exempel `https://reknir.example.com/mcp` |
| Utveckling | `http://localhost:8090/mcp` (porten ställs in med `MCP_PORT`) |

| Program | Logga in | Nyckel | Läge |
|---|---|---|---|
| Claude på webben | Ja | Ja | Nyckeln är provad med riktiga samtal, inloggningen är inte provad |
| Claude i mobilen | Ja | Inte bekräftat av Anthropic | Inte provat |
| ChatGPT på webben | Ja | Nej | Inte provat. Kräver Business, Enterprise eller Edu enligt OpenAI |
| ChatGPT i mobilen | Nej | Nej | OpenAI tillåter egna anslutningar bara på webben |
| Gemini-appen | Ja | Nej | Inte provat. Google tillåter egna anslutningar bara i USA och på engelska |
| Claude Code | Ja | Ja | Båda är provade |
| Codex från OpenAI (datorn, terminalen och kodredigeraren) | Ja | Ja | Båda är provade i terminalen |
| Gemini CLI | Ja | Ja | Båda är provade |
| Mistral, Copilot Studio | Ja, enligt deras dokumentation | Ja, enligt deras dokumentation | Inte provat |

Program på webben och i mobilen måste kunna nå Reknir från internet med HTTPS, till exempel genom Cloudflare-tunneln i [docs/CLOUDFLARE.md](../docs/CLOUDFLARE.md). Program på din egen dator behöver bara nå Reknir på ditt nätverk.

### Claude på webben och i mobilen

Lägg till Reknir i webbläsaren. Enligt Anthropic ansluter Claude på samma sätt från datorn och mobilen, men det är inte provat i mobilen än.

1. Öppna <https://claude.ai/customize/connectors>, klicka på **Add** och sedan **Add custom connector**.
2. Ange adressen som slutar på `/mcp` och klicka på **Continue**.
3. Välj under **Sign-in method**:
   - **OAuth** och **Automatic registration (DCR)** för att logga in, eller
   - **API key** för en nyckel. Klistra in den utan ordet Bearer och välj **Authorization: Bearer** under **Send as**.
4. Klicka på **Add**, och på **Connect** om den knappen visas. Loggar du in öppnas Reknir.
5. Slå på Reknir i chatten under **+** och **Connectors**.

Servern måste svara på den vanliga HTTPS-porten, 443.

### ChatGPT på webben

Kräver ChatGPT Business, Enterprise eller Edu, och att du är administratör eller ägare där eller har fått rätt att lägga till egna anslutningar.

1. Öppna **Plugins** i ChatGPT, klicka på plustecknet och välj **Add custom MCP server**.
2. Ange ett namn och adressen som slutar på `/mcp`. Välj inloggning med OAuth. Frågar ChatGPT hur det ska registrera sig, välj **DCR**.
3. Kryssa i **I understand and want to continue** och klicka på **Create as a plugin**.
4. Logga in i Reknir när sidan öppnas, välj företag och tryck på **Tillåt**.
5. Skriv `@` i chatten och välj Reknir.

ChatGPT frågar om lov innan det lägger ett förslag.

### Gemini-appen

Google tillåter egna anslutningar bara för personliga konton i USA, för den som har fyllt 18, på engelska och med **History** påslaget.

1. Öppna <https://gemini.google.com> på datorn och gå till **Settings** och **Connected Apps**.
2. Klicka på **Add a custom app** under **Custom apps** och ange adressen som slutar på `/mcp`.
3. Logga in i Reknir när sidan öppnas, välj företag och tryck på **Tillåt**.
4. Skriv `@` i chatten och välj Reknir. Det fungerar sedan i mobilen också.

### Claude Code

```bash
claude mcp add --transport http reknir https://reknir.example.com/mcp
claude mcp login reknir
```

Med en nyckel i stället:

```bash
claude mcp add --transport http reknir https://reknir.example.com/mcp --header "Authorization: Bearer rknr_..."
```

### Codex

```bash
codex mcp add reknir --url https://reknir.example.com/mcp
codex mcp login reknir
```

Med en nyckel i stället:

```bash
export REKNIR_API_KEY="rknr_..."
codex mcp add reknir --url https://reknir.example.com/mcp --bearer-token-env-var REKNIR_API_KEY
```

Codex sparar bara namnet på variabeln, inte nyckeln. Variabeln måste därför finnas varje gång Codex startar. Terminalen, datorprogrammet och tillägget i kodredigeraren delar samma inställning (`~/.codex/config.toml`).

### Gemini CLI

```bash
gemini mcp add --transport http --scope user reknir https://reknir.example.com/mcp
```

Starta sedan `gemini` och skriv `/mcp auth reknir`. Med en nyckel i stället:

```bash
gemini mcp add --transport http --header "Authorization: Bearer rknr_..." --scope user reknir https://reknir.example.com/mcp
```

Kör Gemini i en mapp som du har markerat som betrodd. Annars är anslutningen avstängd. Med `gemini -p` kan Gemini inte fråga om lov, och då får AI:n inte se Reknirs verktyg om du inte har tillåtit dem i förväg.

### Andra program

Ange adressen som slutar på `/mcp` och välj **Streamable HTTP** om programmet frågar. Välj OAuth om det finns. Välj annars en nyckel och lägg till huvudet `Authorization: Bearer rknr_...`. Vissa program har ett fält för en nyckel eller token och skriver `Bearer` själva.

### Claude Desktop

Claude Desktop och andra program som startar servern själva använder stdio. Då behövs ingen container, men datorn måste nå Reknir och du behöver en [nyckel](#skapa-en-nyckel). Installera med `pip install ./mcp-server` (Python 3.11 eller senare) och ange:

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

### Kvitton

En fil som du lägger i chatten kommer inte till Reknir av sig själv. Be AI:n om en uppladdningslänk och öppna den, till exempel i mobilen, där du kan fota kvittot. Ett program som får köra kommandon på din dator, som Claude Code, Codex och Gemini CLI, kan skicka filen själv med samma länk. Du kan också lägga till filen på förslagets sida innan du godkänner.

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
| 401 | Programmet är inte inloggat, eller så är nyckeln felskriven eller spärrad |
| Programmet hittar ingen inloggning | Den är inte påslagen under **Användare**, `APP_URL` är inte en adress med `https`, eller så stoppar en brandvägg eller ett robotskydd framför Reknir AI-tjänsten |
| "Reknir känner inte igen programmet" | Reknir har återställts från en äldre backup, eller så väntade du mer än 30 dagar med att logga in. Ta bort Reknir i programmet och lägg till det på nytt |
| "Adressen ska vara …" | Du har lagt in en annan adress i programmet än den som Reknir har i `APP_URL` |
| 421 `Invalid Host header` | Adressen är inte den i `APP_URL`. Lägg till den i `MCP_ALLOWED_HOSTS`, till exempel `192.168.1.100,reknir.local` |
| 403 `Invalid Origin header` | En webbplats som inte är tillåten försöker nå servern. Är det din AI-tjänst, lägg till dess adress i `MCP_ALLOWED_ORIGINS` |
| 502 | Containern `mcp` är inte igång. Slå på den med `COMPOSE_PROFILES=mcp`, se [Anslut](#anslut) |
| 503 | Reknirs backend svarar inte |

## För utvecklare

Servern är ett eget Python-paket med en egen container, eftersom MCP-paketet kräver nyare beroenden än backend. All data hämtas med Reknirs REST-API och den nyckel eller inloggning som följde med frågan. Servern sparar varken nycklar eller data, och reglerna för vem som får se vad finns bara i backend.

Inloggningen är OAuth 2.1 enligt MCP-standarden och finns i backend. MCP-servern svarar 401 med en hänvisning dit. Hur den fungerar står i [docs/AUTH_SETUP.md](../docs/AUTH_SETUP.md).

| Fil | Innehåll |
|---|---|
| `src/reknir_mcp/server.py` | Instruktioner till AI:n och registrering av verktygen |
| `src/reknir_mcp/tools.py` | Verktygen som läser |
| `src/reknir_mcp/proposals.py` | Verktygen som lägger förslag |
| `src/reknir_mcp/guides/` | Guiderna |
| `src/reknir_mcp/api.py` | Anrop till Reknir och felmeddelanden |
| `src/reknir_mcp/http.py` | Kontroll av inloggning, nyckel och adress |
| `src/reknir_mcp/documents.py` | Kvitton och PDF:er till bild och text |
| `backend/app/services/ai_context_service.py` | Företagets förutsättningar och regler |
| `backend/app/services/oauth_service.py` | Inloggningen för AI-program |
| `frontend/src/pages/ConnectProgram.tsx` | Sidan där en person tillåter ett program |
| `backend/app/services/proposal_service.py` | Provkörning, kontroller och godkännande av förslag |

Testerna kör alla verktyg, och inloggningen genom nginx, mot en riktig Reknir med en egen, tom databas:

```bash
docker compose -f mcp-server/docker-compose.test.yml up --build --exit-code-from tests
docker compose -f mcp-server/docker-compose.test.yml down --volumes
```
