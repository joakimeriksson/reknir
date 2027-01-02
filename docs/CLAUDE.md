# REKNIR - Svenska Bokföringssystem

## Översikt
Reknir är ett komplett bokföringssystem byggt för svenska företag med stöd för dubbel bokföring enligt svensk standard (BAS-kontoplan).

## Teknisk Stack

### Backend
- **FastAPI** - Python web framework
- **SQLAlchemy ORM** - Databashantering
- **PostgreSQL** - Databas
- **Alembic** - Databasmigrationer
- **Pydantic** - Datavalidering
- **WeasyPrint** - PDF-generering
- **Jinja2** - HTML-mallar för PDF

### Frontend
- **React 18** med TypeScript
- **React Router** - Routing
- **Axios** - HTTP-klient
- **Tailwind CSS** - Styling
- **Lucide React** - Ikoner

## Projektstruktur

```
reknir/
├── backend/
│   ├── app/
│   │   ├── models/           # SQLAlchemy modeller
│   │   ├── schemas/          # Pydantic schemas
│   │   ├── routers/          # API endpoints
│   │   ├── services/         # Affärslogik
│   │   └── database.py       # Databaskonfiguration
│   ├── alembic/              # Databasmigrationer
│   └── main.py               # FastAPI application
├── frontend/
│   ├── src/
│   │   ├── pages/            # React sidor/komponenter
│   │   ├── services/         # API-klienter
│   │   ├── types/            # TypeScript typer
│   │   └── App.tsx           # Huvudapplikation
│   └── package.json
├── mcp-server/               # MCP-server för AI-program (se mcp-server/README.md)
├── receipts/                 # Utläggskvitton
├── invoices/                 # Fakturabilagor
├── uploads/                  # Uppladdade filer (logotyper)
│   └── logos/                # Företagslogotyper
├── backups/                  # Backup-arkiv (.tar.gz = pg_dump + filer; .zip = JSON-arkiv)
└── docker-compose.dev.yml    # Container orchestration (dev)
```

## Huvudfunktioner

### 1. Räkenskapsår och Kontoplan

#### Räkenskapsår (Fiscal Years)
Varje företag kan ha flera räkenskapsår. Varje räkenskapsår har sin egen kontoplan.

**Viktiga principer:**
- Varje konto tillhör ett specifikt räkenskapsår
- Samma kontonummer kan finnas i flera år, men det är olika konton i systemet
- Verifikationer kopplas till konton i ett specifikt räkenskapsår
- Konton med transaktioner kan inte tas bort, endast inaktiveras

#### Skapa första räkenskapsåret (Onboarding)

Under onboarding när ett företag skapas:
1. Användaren skapar företaget via `/setup` (Setup-sidan)
2. Användaren skapar första räkenskapsåret: `POST /api/fiscal-years/`
3. Användaren väljer om BAS-kontoplanen ska importeras:
   - **JA**: `POST /api/companies/{id}/seed-bas?fiscal_year_id={fy_id}`
     - Systemet skapar 61 BAS-konton knutna till räkenskapsåret
     - Alla konton får `opening_balance = 0` och `current_balance = 0`
     - Standardkonton initialiseras automatiskt: `POST /api/companies/{id}/initialize-defaults`
     - Konteringsmallar skapas: `POST /api/companies/{id}/seed-templates`
   - **NEJ**: Inga konton skapas, användaren lägger till egna konton senare

Ett företag som skapas senare (Systeminställningar) får samma fråga när dess första räkenskapsår skapas i inställningarna
(`components/settings/ImportBasDialog.tsx`). Sidan Kontoplan har en knapp så länge det valda året saknar konton: den kopierar
kontoplanen från året före, eller importerar BAS om det inte finns något att kopiera. Alla tre använder `importBasChart` i
`utils/basChart.ts`. Standardkonton och konteringsmallar gäller hela företaget, så de som redan finns ändras inte.

**Viktigt**: Alla konton i första räkenskapsåret skapas med `fiscal_year_id` satt till det nya räkenskapsårets ID.

#### Skapa nytt räkenskapsår (Efterföljande år)

När ett nytt räkenskapsår skapas i Settings:
1. Användaren skapar räkenskapsåret: `POST /api/fiscal-years/`
2. **Automatiskt**: Frontend anropar `POST /api/fiscal-years/{new_fy_id}/copy-chart-of-accounts`
   (`fiscal_year_service.copy_chart_of_accounts`). Finns inget att kopiera frågar Reknir om BAS-kontoplanen ska importeras
   - Backend tar närmast föregående räkenskapsår (eller `source_fiscal_year_id`); det nya året måste sakna konton
   - Alla konton kopieras från föregående år till det nya året
   - Varje konto får ett nytt `id` men behåller samma `account_number` och `sru_code`
   - **Balanskonton** (klass 1–2): `opening_balance` = föregående års UB (IB + allt bokfört under året)
   - **Resultatkonton** (klass 3–8): `opening_balance = 0` (nollställs inför nytt år)
   - `current_balance` sätts till samma värde som `opening_balance`
   - `active`/`inactive` status bevaras från föregående år
   - `is_bas_account` bevaras

**Exempel**:
```
År 2024:
  - Konto ID=100, account_number=1930 (Bankkonto, Asset)
    opening_balance=0, current_balance=50000

  - Konto ID=101, account_number=3001 (Försäljning, Revenue)
    opening_balance=0, current_balance=200000

År 2025 (efter kopiering):
  - Konto ID=200, account_number=1930 (Bankkonto, Asset)
    opening_balance=50000, current_balance=50000  ← Balanseras från 2024

  - Konto ID=201, account_number=3001 (Försäljning, Revenue)
    opening_balance=0, current_balance=0  ← Nollställs för nytt år
```

**Ingående balanser och bokslut:** bokslutet (avsnitt 15) skapar nästa år om det saknas och sätter dess IB
från årets UB när året stängs. Om något bokförs i föregående år efter att det nya årets IB satts, visar
`GET /api/fiscal-years/{id}/opening-balance-check` vilka konton som skiljer sig, och
`POST /api/fiscal-years/{id}/carry-opening-balances` sätter IB på nytt. `current_balance` ändras lika mycket
som IB, så det som redan bokförts i det nya året ligger kvar.

#### Kontohantering mellan räkenskapsår

**Viktiga principer:**
- Varje konto är **unikt per räkenskapsår** via `fiscal_year_id`
- Samma kontonummer kan finnas i flera år, men är olika konton i systemet
- Ändringar i ett års kontoplan påverkar INTE andra år
- Default accounts matchar automatiskt via kontonummer mellan år

**Användning av konton:**
- När användare skapar verifikation väljs räkenskapsår (via datum eller explicit val)
- Systemet visar bara konton från det valda räkenskapsåret
- Inaktiva konton visas inte i dropdowns för nya verifikationer
- Inaktiva konton visas fortfarande i rapporter och historik

**Redigering och borttagning:**
- Konton kan läggas till i vilket räkenskapsår som helst
- Konton kan redigeras (namn, beskrivning, typ, aktiv/inaktiv)
- Konton med transaktioner KAN INTE tas bort
- Konton utan transaktioner KAN tas bort
- Inaktivering är det rekommenderade sättet att "gömma" konton

**API Endpoints:**
- `POST /api/fiscal-years/` - Skapa nytt räkenskapsår
- `GET /api/fiscal-years/?company_id={id}` - Lista räkenskapsår
- `GET /api/fiscal-years/current/by-company/{id}` - Hämta aktuellt räkenskapsår
- `POST /api/fiscal-years/{id}/copy-chart-of-accounts` - Kopiera kontoplan från föregående år
- `GET /api/fiscal-years/{id}/opening-balance-check` - Konton där IB skiljer sig från föregående års UB
- `POST /api/fiscal-years/{id}/carry-opening-balances` - Sätt IB från föregående års UB
- `POST /api/fiscal-years/{id}/assign-verifications` - Tilldela verifikationer till räkenskapsår
- `GET /api/accounts/?company_id={id}&fiscal_year_id={fy_id}` - Lista konton för specifikt räkenskapsår
- `POST /api/companies/{id}/seed-bas?fiscal_year_id={fy_id}` - Importera BAS-kontoplan för specifikt räkenskapsår

#### Kontoplan (BAS)
- Import av BAS-kontoplan (svensk standard, 61 konton)
- Kontohantering med typer baserade på BAS-strukturen:
  - **ASSET** (1xxx) - Tillgångar
  - **EQUITY_LIABILITY** (2xxx) - Eget kapital och skulder
  - **REVENUE** (3xxx) - Intäkter
  - **COST_GOODS** (4xxx) - Kostnader för varor/material
  - **COST_LOCAL** (5xxx) - Lokalkostnader
  - **COST_OTHER** (6xxx) - Övriga kostnader
  - **COST_PERSONNEL** (7xxx) - Personalkostnader
  - **COST_MISC** (8xxx) - Diverse kostnader
- Kontoreskontra (huvudbok per konto)
- Automatisk balansuppdatering vid bokföring
- **Konton är alltid knutna till ett specifikt räkenskapsår**

**Viktiga BAS-konton:**
- **1510** - Kundfordringar (Asset)
- **1930** - Företagskonto/Bankgiro (Asset, standard bankkonto för alla betalningar)
- **2440** - Leverantörsskulder (Equity/Liability)
- **2641** - Ingående moms 25% (Equity/Liability)
- **2890** - Upplupna kostnader (Equity/Liability, anställdas utlägg)
- **2610-2650** - Utgående moms (Equity/Liability: 2611=25%, 2621=12%, 2631=6%)
- **3xxx** - Intäktskonton (Revenue: 3001=25%, 3002=12%, 3003=6%, 3100=0%)
- **4xxx-8xxx** - Kostnadskonton (Cost)

### 2. Verifikationer
- Automatisk numrering per serie (A, B, C, etc.)
- Dubbel bokföring (debet = kredit)
- Låsning av verifikationer
- Detaljvy med balansverifiering
- Koppling till fakturor och utlägg

**Routes:**
- `/verifications` - Lista
- `/verifications/:id` - Detaljvy

### 3. Kundfakturor (Utgående)
- Skapande av fakturor med rader
- PDF-generering
- Statusflöde: Draft → Sent → Paid
- Automatisk verifikation vid utskick
- Automatisk betalningsverifikation

**Bokföring vid utskick:**
```
Debet:  1510 Kundfordringar         [Total]
Kredit: 3xxx Intäktskonton          [Netto per rad]
Kredit: 26xx Utgående moms          [Moms per momssats]
```

**Bokföring vid betalning:**
```
Debet:  1930 Bankkonto              [Belopp]
Kredit: 1510 Kundfordringar         [Belopp]
```
Betalar kunden mer än det som är kvar bokförs hela beloppet på 1930. Det som är för mycket hamnar på 2420, utan moms och
med båda metoderna. En för stor betalning till en leverantör hamnar på 1680 (`split_payment` i `invoice_service.py`).
Beloppet måste vara större än noll. Rutan i gränssnittet är `components/PaymentDialog.tsx`, överallt.

**API Endpoints:**
- `POST /api/invoices/` - Skapa faktura
- `GET /api/invoices/{id}` - Hämta faktura
- `POST /api/invoices/{id}/send` - Färdigställ och bokför (skickar inget till kunden)
- `POST /api/invoices/{id}/mark-paid` - Markera betald
- `POST /api/invoices/{id}/cancel` - Makulera en obetald faktura. Är den bokförd vänds verifikationen med en ny,
  daterad i dag (`invoicing_service.cancel`, gäller även leverantörsfakturor)
- `GET /api/invoices/{id}/pdf` - Ladda ner PDF

**Routes:**
- `/invoices` - Lista
- `/invoices/:id` - Detaljvy

### 4. Leverantörsfakturor (Inkommande)
- Registrering av inkommande fakturor
- Filuppladdning (bilagor)
- Statusflöde: Draft → Sent (Bokförd) → Paid
- Automatisk verifikation vid bokföring
- Automatisk betalningsverifikation

**Bokföring vid registrering:**
```
Debet:  6xxx Kostnadskonton         [Netto per rad]
Debet:  2641 Ingående moms 25%      [Moms]
Kredit: 2440 Leverantörsskulder     [Total]
```
Ett företag som inte är momsregistrerat får inte dra av momsen. Då läggs den på kostnadskontot (`cost_and_input_vat` i `invoice_service.py`, gäller även utlägg och bokslutets obetalda fakturor), och kundfakturor med moms avvisas.

**Bokföring vid betalning:**
```
Debet:  2440 Leverantörsskulder     [Belopp]
Kredit: 1930 Bankkonto              [Belopp]
```

**API Endpoints:**
- `POST /api/supplier-invoices/` - Skapa leverantörsfaktura (409 om leverantören redan har en faktura med samma nummer, `allow_duplicate` sparar ändå)
- `GET /api/supplier-invoices/{id}` - Hämta faktura
- `POST /api/supplier-invoices/{id}/register` - Bokför
- `POST /api/supplier-invoices/{id}/mark-paid` - Markera betald
- `POST /api/supplier-invoices/{id}/cancel` - Makulera, som för kundfakturor
- `POST /api/supplier-invoices/{id}/attachments` - Länka befintlig bilaga
- `GET /api/supplier-invoices/{id}/attachments` - Lista bilagor
- `DELETE /api/supplier-invoices/{id}/attachments/{attachment_id}` - Ta bort bilaga-länk

**Routes:**
- `/invoices` - Lista (samma sida som kundfakturor)
- `/supplier-invoices/:id` - Detaljvy

### 5. Utlägg (Personalutlägg)
- Registrering av personalutlägg
- Kvittouppladdning (bilder, PDF)
- Statusflöde: Draft → Submitted → Approved → Paid
- Automatisk verifikation vid godkännande
- Automatisk betalningsverifikation

**Bokföring vid godkännande:**
```
Debet:  6xxx Kostnadskonto          [Netto]
Debet:  2641 Ingående moms          [Moms]
Kredit: 2890 Anställdas skuld       [Total]
```

**Bokföring vid betalning:**
```
Debet:  2890 Anställdas skuld       [Belopp]
Kredit: 1930 Bankkonto              [Belopp]
```

**API Endpoints:**
- `POST /api/expenses/` - Skapa utlägg
- `GET /api/expenses/{id}` - Hämta utlägg
- `POST /api/expenses/{id}/submit` - Skicka för godkännande
- `POST /api/expenses/{id}/approve` - Godkänn
- `POST /api/expenses/{id}/book` - Bokför
- `POST /api/expenses/{id}/mark-paid` - Markera betald
- `POST /api/expenses/{id}/upload-receipt` - Ladda upp kvitto
- `GET /api/expenses/{id}/receipt` - Ladda ner kvitto

**Routes:**
- `/expenses` - Lista
- `/expenses/:id` - Detaljvy

### 6. Kunder & Leverantörer
- Hantering av kundregister
- Hantering av leverantörsregister
- Leverantörers betalningsuppgifter (bankgiro, plusgiro, bankkonto med clearing/kontonummer, IBAN/BIC)
- Koppling till fakturor

### 7. Momsrapportering
- Momsrapport per period
- Filtrering på datum
- Exkludera momsredovisningsverifikationer
- Periodsöversikt per år
- Export till Excel

**API Endpoints:**
- `GET /api/reports/vat-report` - Momsrapport
- `GET /api/reports/vat-periods` - Periodsöversikt

### 8. Finansiella Rapporter
- Balansräkning
- Resultaträkning
- Per räkenskapsår
- Konto 8990–8999 räknas inte med i resultaträkningen. Där bokför bokslutet årets resultat mot eget kapital.
  Efter bokslutet ligger resultatet på 2099/2019, så balansräkningen lägger inte till det en gång till
  (`result_booked_to_equity`).

### 9. SIE4 Import/Export
- Import av SIE4-filer
- Export till SIE4-format: teckenkodning PC8 (cp437), `#UB` för balanskonton och `#RES` för resultatkonton
- Kompatibelt med andra bokföringsprogram

### 10. Konteringsmallar (Posting Templates)
- Skapande av återanvändbara konteringsmallar
- Formelbaserade beräkningar med variabeln `{total}`
- Automatisk beräkning av konteringsrader
- Malleditor med drag-and-drop sortering
- Förutfyllda svenska standardmallar
- **Stöd för flera räkenskapsår:** Mallar refererar till konton via kontonummer och översätts automatiskt till rätt räkenskapsår vid användning

**Formelexempel:**
- `{total}` - Totalbelopp
- `{total} * 0.25` - 25% av totalbelopp (t.ex. moms)
- `-{total}` - Negativt belopp
- `{total} * 1.25` - Totalbelopp plus 25%

**Hantering av räkenskapsår:**
Mallar skapas med konton från ett specifikt räkenskapsår (vanligtvis det första). När mallen används:
1. Användaren anger vilket räkenskapsår de arbetar i
2. Systemet hittar motsvarande konton (samma kontonummer) i det valda räkenskapsåret
3. Verifikationsrader skapas med konton från det aktuella räkenskapsåret

Detta innebär att en mall skapad år 2024 automatiskt fungerar år 2025, förutsatt att motsvarande konton finns i båda åren.

**API Endpoints:**
- `POST /api/posting-templates/` - Skapa mall
- `GET /api/posting-templates/` - Lista mallar
- `GET /api/posting-templates/{id}` - Hämta mall
- `PUT /api/posting-templates/{id}` - Uppdatera mall
- `DELETE /api/posting-templates/{id}` - Ta bort mall
- `POST /api/posting-templates/{id}/execute` - Kör mall (kräver fiscal_year_id i request body)
- `PATCH /api/posting-templates/reorder` - Ändra sortering

**Routes:**
- `/settings` - Företagsinställningar (fliken "Konteringsmallar")

### 10b. Bokföringsregler (docs/COMPLIANCE.md)
- Verifikationer ändras inte (PATCH 403 i produktion); rättelse via `POST /api/verifications/{id}/reverse` (`ledger_service.create_reversal`)
- Numrering per serie **och räkenskapsår** (`ledger_service.next_verification_number`)
- Periodlås: `period_locks`, `ledger_service.assert_period_open` i alla bokföringsvägar; `POST /api/companies/{id}/period-locks`.
  Senaste raden gäller. Admin flyttar låset bakåt med motivering: `POST .../period-locks/move-back`
- Luckor: `GET /api/verifications/gaps`, förklaringar i `verification_gap_explanations`, visas på dashboard
- Audit log: `audit_log` via mapper events i `audit_service` (användare via contextvar från auth); `GET /api/audit-log/`
- Rapporter: `GET /api/reports/aging`, `GET /api/reports/cash-flow`

### 11. Backup & Restore
- Systembackup (`reknir_backup_*.tar.gz`, `backup_service.create_backup`): pg_dump av hela databasen,
  alla filer under uploads (bilagor, arkiverade faktura-PDF:er, kvitton, logotyper, AI-uppladdningar)
  och manifest med alembic-revision samt storlek och SHA-256 per fil (`layout: 2`).
  Återställning: `restore_service.py` (checksummor → extract → temp-DB + pg_restore → filer →
  `alembic upgrade head` → validering → swap). Migreringarna lyfter en äldre backup till aktuellt
  schema, och nya tabeller kommer med utan ändringar i backupkoden.
- Portabelt arkiv (`reknir_backup_*.zip`, `backup --json`): alla tabeller som JSON/JSONL, alla filer,
  SIE4 per räkenskapsår, JSON Schema och manifest med SHA-256. Till för att flytta och arkivera.
  Format: `app/schemas/archive.py` (Pydantic-modellerna ÄR formatet, `format_version`).
  Export: `app/services/archive_export_service.py`. Verifiering + import: `archive_import_service.py`.
  Se `docs/PORTABLE_ARCHIVE.md`.
- Manuell och schemalagd backup (konfigurerbart intervall och retention)
- Kalenderbaserad backup-väljare med snabbåtkomst till senaste backuper
- Restore från server eller uppladdad fil (.tar.gz eller .zip)
- Radering av backuper
- Företagsarkiv: export/import av ett enskilt företag (utan användare/lösenord) som nytt företag
- CLI: `backup [--json] [--no-ai]`, `list-backups`, `verify-backup`, `restore`, `export-company`, `import-company`, `bokio-import` (`docs/BOKIO_IMPORT.md`, `app/services/bokio_import_service.py`)
- `pg_dump`/`pg_restore` i backend-imagen måste vara minst samma huvudversion som PostgreSQL-servern
- Metadata per backup: appversion, schemaversion, format, företag, antal poster, storlek, tidpunkt
- Filer lagras under `settings.uploads_dir` (`/app/uploads`): `attachments/`, `logos/`, `ai_uploads/` (`app/services/storage.py`)

**API endpoints:**
- `POST /api/backup/create` - Skapa ny backup (returnerar metadata)
- `GET /api/backup/list` - Lista alla backuper
- `GET /api/backup/download/{filename}` - Ladda ner backup
- `GET /api/backup/export-company/{company_id}` - Exportera ett företag som arkiv
- `POST /api/backup/import-company` - Importera företagsarkiv som nytt företag
- `DELETE /api/backup/{filename}` - Radera backup
- `POST /api/backup/restore/{filename}` - Återställ från server-backup
- `POST /api/backup/restore` - Återställ från uppladdad fil
- `GET /api/backup/schedule` - Hämta schema-inställningar
- `PUT /api/backup/schedule` - Uppdatera schema-inställningar

**Routes:**
- `/system-settings` - Systeminställningar (fliken "Backup", admin); företagsimport under fliken "Företag"
- `/settings` - Företagsinställningar (fliken "Import/Export": SIE4 och export av företagsarkiv)

### 12. Företagsinställningar
- Företagsinformation med automatiskt VAT-nummer
- Bolagsform (`company_form`: aktiebolag eller enskild firma). Reknir föreslår den utifrån organisationsnumret.
  Den styr bokslutet, deklarationen och deadlines (`services/company_forms.py`).
- Logotypuppladdning och visning
- Flikbaserad navigation (Företag, Konton, Räkenskapsår, Mallar, Import)
- Initialisering av standardkonton
- Import av BAS-kontoplan
- Import av standardmallar

**VAT-nummer:**
- Automatisk beräkning från organisationsnummer
- Format: SE + 10 siffror + 01
- Exempel: 556644-4354 → SE556644435401
- Visas på fakturor och i företagsinformation

**Logotyphantering:**
- Format: PNG, JPEG
- Max storlek: 5MB
- Förhandsvisning i inställningar
- Automatisk visning på faktura-PDF
- UUID-baserade filnamn för säkerhet

**API Endpoints:**
- `POST /api/companies/{id}/logo` - Ladda upp logotyp
- `GET /api/companies/{id}/logo` - Hämta logotyp
- `DELETE /api/companies/{id}/logo` - Ta bort logotyp
- `POST /api/companies/{id}/initialize-defaults` - Initiera standardkonton
- `POST /api/companies/{id}/seed-bas` - Importera BAS-kontoplan
- `POST /api/companies/{id}/seed-templates` - Importera standardmallar

**Routes:**
- `/settings` - Företagsinställningar för valt företag (flikar: Företag, Räkenskapsår med periodlåsning
  och bokslutsstatus, Konteringsmallar, Import/Export, Bilagor, Historik)
- `/system-settings` - Systeminställningar, admin (flikar: Företag med nytt företag och import av
  företagsarkiv, Backup, AI-assistent). `POST /api/companies/` kräver admin.
- `/account` - Mitt konto (profil, lösenord, delad vy); nås via namnet längst ned i sidomenyn

### 13. AI-assistent
Integrerad chattassistent som körs via Ollama (lokal LLM). AI:n interagerar med systemets REST-API via HTTP-anrop med användarens JWT-token.

**Arkitektur:**
- `ollama_service.py` — HTTP-klient mot Ollama
- `ai_api_client.py` — Anropar backendns egna API med användarens JWT
- `ai_tools.py` — 20 läsverktyg + 11 skrivverktyg i OpenAI function-calling format
- `ai_chat_service.py` — Verktygsloop (max 5 rundor), SSE-streaming
- `ai_system_prompt.py` — Svensk systemprompt med bokföringsregler

**Verktygsloop:**
1. Skicka meddelandehistorik + systemprompt + verktygsdefinitioner till Ollama
2. Text → strömma till frontend
3. Läsverktyg → kör direkt, lägg till resultat, nästa runda
4. Skrivverktyg → öppna riktigt formulär i frontend med förpopulerade fält
5. Sista rundan → skicka utan verktyg för att tvinga textsvar

**Formulärintegration:**
Skrivverktyg öppnar befintliga formulär (InvoiceForm, VerificationForm, etc.) med förpopulerade fält via `AIFormContext`.

**Databas:**
- `ai_settings` — singleton med konfiguration
- `chat_sessions` — per användare + företag
- `chat_messages` — kopplade till session (cascade delete)
- `ai_uploads` — temporära filer, separerade från bokföringens bilagor

**API Endpoints:**
- `GET /api/ai/health` — Kontrollera Ollama-status
- `GET/PUT /api/ai/settings` — AI-inställningar
- `GET /api/ai/models` — Lista Ollama-modeller
- `POST /api/ai/chat` — Skicka meddelande, SSE-ström
- `POST /api/ai/chat/approve` — Godkänn/neka verktygsförslag
- `POST /api/ai/chat/upload` — Ladda upp fil
- `GET/DELETE /api/ai/sessions` — Hantera chattsessioner

**Routes:**
- `/system-settings` — Systeminställningar (fliken "AI-assistent", admin)

**Företagets förutsättningar för en AI:**
`services/ai_context_service.py` och `GET /api/companies/{id}/ai-context` samlar bolagsform, moms, bokföringsmetod,
räkenskapsår, låst period, standardkonton, obetalda fakturor, deadlines och reglerna i klartext (`rules`) för just det
företaget. Chatten (`get_company_info`) och MCP-servern använder samma svar. En ny regel läggs in här, inte i en prompt.
Ett personnummer (enskild firma) lämnas aldrig ut.

**MCP-server (`mcp-server/`):**
Låter AI-program som Claude, ChatGPT, Codex och Gemini läsa bokföringen och lägga förslag, över HTTP på `/mcp` eller med
stdio. Eget paket och egen container, eftersom MCP-paketet kräver nyare beroenden än backend. I produktion startar containern
bara med `COMPOSE_PROFILES=mcp`. Resten av Reknir fungerar utan den, och med stdio behövs den inte. Den gör allt genom
REST-API:et med nyckeln eller inloggningen som följde med frågan och sparar inget. Verktygens scheman hålls enkla (`_plain` i
`server.py`), eftersom programmen förstår olika delar av JSON Schema. Se `mcp-server/README.md` för anslutning,
verktyg, guider och tester.

**Inloggning för AI-program (`services/oauth_service.py`, `routers/oauth.py`, sidan `/oauth/authorize`):**
OAuth 2.1 enligt MCP-standarden, för program som inte tar emot en nyckel (ChatGPT på webben, Gemini-appen). En
administratör väljer företag och nivå, och då skapas ett vanligt bot-konto (`users.oauth_host` är satt). Nivån kan aldrig
bli `full`. Avstängt tills en administratör slår på det under Användare (`ai_settings.programs_may_sign_in`), och
fungerar bara när `APP_URL` är `https` eller `localhost`. Se `docs/AUTH_SETUP.md`.

**Förslag (`services/proposal_service.py`, `/api/proposals`, sidan `/proposals`):**
En AI lägger ett förslag och en person godkänner, ändrar eller avslår det. Inget bokförs före godkännandet.

- Slag: `verification`, `supplier_invoice` (även ny leverantör och betalning), `customer_invoice` (även ny kund),
  `payment`, `expense` och `reversal`. Innehållet beskrivs i `schemas/proposal.py`, med kontonummer i stället för id.
- **Samma kod provkör och bokför.** `try_out` kör förslaget på riktigt och rullar tillbaka. Personen ser alltså exakt det
  som bokförs. Därför gör tjänsterna (`invoicing_service`, `correction_service`, `expense_service`) aldrig `commit`: det
  gör bara routern.
- Godkännandet kör allt på nytt och jämför med ett fingeravtryck av det personen såg. Skiljer det sig blir det 409. Två
  samtidiga godkännanden bokför en gång (`with_for_update`).
- Bot-konton har en nivå: `read`, `propose` eller `full` (`dependencies.py`). Ingen nivå får godkänna, ändra eller avslå.
- Personen ändrar ett steg i samma formulär som när posten läggs in för hand (`onSave` i formulären). AI:ns första version
  sparas i `original_payload`.
- Kvitton: `AttachmentLink` skapas vid godkännandet, så filen följer med till fakturan och verifikationen.
  `/api/upload-links` ger en engångslänk (15 minuter, en fil) som öppnas utan inloggning på `/upload/:token`.

**Köp från andra EU-länder (`services/reverse_charge.py`):**
Leverantörsfakturor har `vat_type`: `domestic`, `eu_goods` eller `eu_services`. För EU-köp räknar Reknir ut momsen på
2614/2624/2634 och 2645. Beloppet hamnar på 4515–4517 (varor, ruta 20) eller 4535–4537 (tjänster, ruta 21). Väljs ett annat
kostnadskonto bokförs beloppet även där, med 4598 som motkonto.

### 14. Anläggningsregister
Inventarier, datorer, bilar och maskiner med avskrivningsplan. Koden finns i `services/fixed_asset_service.py`
och modellerna i `models/fixed_asset.py`.

- Kategorier med BAS-konton (tillgång / ackumulerade avskrivningar / kostnad): inventarier 1220/1229/7832,
  datorer 1250/1259/7835, bilar 1240/1249/7834, maskiner 1210/1219/7831
- Linjär avskrivning per månad från anskaffningsmånaden ned till restvärdet. Nyttjandetiden anges i månader
  (förval 60, alltså fem år som K2 tillåter). Varje år avrundas till hela kronor från det ackumulerade beloppet,
  så att åren tillsammans blir exakt det avskrivningsbara beloppet.
- Tillgångar från ett tidigare system: ingående ackumulerad avskrivning per ett datum
- Avstämning mellan register och huvudbok per konto. Alla 12xx-konton som skrivs av räknas med, även sådana utan
  egen kategori (t.ex. 1221). Pågående anläggningar och förskott (128x), konst (1291) och djur (1292) räknas inte.
- Inköp på tillgångskonton som inte finns i registret visas som förslag (`purchase-candidates`). Tillgången ligger
  kvar på kontot där inköpet är bokfört, så ett inköp på 1221 får 1221/1229/7832.
- Immateriella tillgångar (10xx) och ombyggnad av hyrd lokal (112x) har ingen kategori. Bokslutet varnar om de har
  ett värde kvar men ingen avskrivning är bokförd (`outside_register`).
- Bokslutet bokför årets avskrivning och sparar den per tillgång och år i `fixed_asset_depreciations`.
  Ekonomiska fält låses när en avskrivning är bokförd, och tillgången kan då inte tas bort.
- Försäljning eller utrangering bokförs direkt: avskrivning t.o.m. månaden före, tillgången bokas ur,
  försäljningen bokförs med moms (2611), och vinst går på 3973, förlust på 7973.
- Inventarier under ett halvt prisbasbelopp får kostnadsföras direkt och behöver inte registreras.

**API Endpoints:**
- `GET /api/fixed-assets/?company_id=&fiscal_year_id=` - Registret för ett år: tillgångar, årets avskrivning, avstämning
- `GET /api/fixed-assets/categories` - Kategorier och konton
- `GET /api/fixed-assets/purchase-candidates?company_id=&fiscal_year_id=` - Inköp som saknas i registret
- `POST /api/fixed-assets/` - Lägg till tillgång
- `GET/PATCH/DELETE /api/fixed-assets/{id}` - Hämta, ändra, ta bort
- `POST /api/fixed-assets/{id}/dispose` - Sälj eller utrangera (bokförs)

**Routes:**
- `/fixed-assets` - Anläggningar (sidomenyn)

### 15. Bokslut (årsbokslut)
En guide per räkenskapsår för aktiebolag och enskild firma (`services/year_end_closing_service.py`, modeller i
`models/year_end_closing.py`). Inget bokförs förrän bokslutet slutförs. Guiden sparar användarens svar, och
konteringsplanen räknas fram ur huvudboken varje gång den visas.

Bolagsformen är en profil i `company_forms.py`. Profilen anger vilket konto resultatet förs mot, om skatt
bokförs och vilken deklaration som görs. Koden frågar profilen och jämför aldrig själva bolagsformen. Satser
per år (bolagsskatt, statslåneränta, prisbasbelopp, K2-gräns, egenavgifter) finns i `tax_rates.py`.

**Stegen:**
1. **Kontroll**: kontroller som antingen stoppar bokslutet eller är varningar som ska kvitteras med en
   kommentar (`run_checks`):
   - Stoppar: året är inte slut, bolagsform saknas, enskild firma utan kalenderår, föregående år öppet,
     IB ≠ föregående års UB, oförklarade luckor, verifikationer som inte balanserar, resultatet redan bokfört
     på 8999, förra årets resultat kvar på 2099 (aktiebolag), skatt (89xx) eller
     periodiseringsfond (881x) bokförd i en enskild firma, bank- eller kassasaldo som saknas eller avviker från
     kontoutdraget, kontantmetodens obetalda fakturor inte bokförda, nästa år stängt.
   - Varningar: moms kvar på 26xx, utkast, reskontran stämmer inte med 1510/2440, negativ kassa, föregående
     års resultat inte disponerat (2098), registret stämmer inte med huvudboken, ingen avskrivning på tillgångar
     som registret inte räknar på, saldo på ett lagerkonto som bokslutet inte använder, löner eller saldo på 2920
     utan semesterlöneskuld, skattekontot avviker, skatt
     redan bokförd på 89xx i ett aktiebolag, och sådant som Reknir inte räknar på i deklarationen:
     byggnader och mark, aktieförsäljning, utdelning, nedskrivning av placeringar, handelsbolag,
     pensionsavsättningar och ersättningsfond (`tax_accounts.UNSUPPORTED`).
   - Avstämning av 19xx och skattekontot 1630 (`year_end_reconciliations`) och en checklista med manuella
     punkter (`year_end_checklist_items`).
2. **Justeringar**: avskrivningar från anläggningsregistret och periodiseringar:
   - förutbetalda och upplupna kostnader och intäkter (17xx/29xx), som återförs första dagen nästa år
   - semesterlöneskuld (2920, med sociala avgifter på 7519/2940)
   - varulager på kontot som företaget redan använder, annars 1460: 1410/4910, 1420/4920, 1440/4940, 1450/4950 eller
     1460/4960 (`STOCK_ACCOUNTS`)

   Semesterlöneskuld och lager anges som saldo, och bara förändringen bokförs. Gränsen för vad som behöver
   periodiseras visas i steget (`tax_rates.accrual_limit`). Den gäller hela fakturan eller avtalet, inte den del som
   flyttas. Aktiebolag (K2): 7 000 kr för år som börjar 2026 eller senare, och för ett förlängt första år som börjar
   efter 30 juni 2025 och slutar 31 december 2026 eller senare, annars 5 000 kr. Enskild firma: 5 000 kr.
3. **Skatt och resultat**:
   - Båda: ej avdragsgilla kostnader och skattefria intäkter hittas på kontots namn och BAS-nummer
     (`tax_accounts.py`). Användaren kan bocka bort ett konto och lägga till ett eget belopp. Beloppet läggs
     till det som kontona visar och ersätter det inte.
   - Båda: särskild löneskatt, 24,26 % av tjänstepensionen på 7410–7419. Det som redan är bokfört på
     7530/7532/7533 räknas av.
   - Aktiebolag: skattemässigt resultat (justeringarna ovan, underskott från tidigare år, schablonintäkt på
     periodiseringsfonder), periodiseringsfond (högst 25 %, återförs senast år 6) och bolagsskatt 20,6 % på
     resultatet avrundat nedåt till hela tiotal kronor. Schablonintäkten justeras när räkenskapsåret inte är
     tolv månader. Den äldsta fonden återförs alltid först. Uppräkningen följer när fondens räkenskapsår
     började: före 2019 106 %, 2019–2020 104 %, därefter 100 %.
   - Aktiebolag: varningen om kontrollbalansräkning räknar eget kapital med den del av de obeskattade reserverna
     som är kvar efter bolagsskatt (25 kap. 14 § aktiebolagslagen).
   - Enskild firma: ingen skatt eller periodiseringsfond bokförs. Användaren fyller i uppgifterna från förra
     årets deklaration och väljer periodiseringsfond (högst 30 %) och kategori för egenavgifter. Sedan visas
     NE-bilagans sida 2 i blankettens ordning, med punkten på Inkomstdeklaration 1 (10.1–10.4).
     Schablonavdraget (R43) följer Skatteverkets tabell: 25 % (full avgift), 10 % (bara
     ålderspensionsavgift), 0 % (född 1937 eller tidigare) eller 20 % (passiv). Kategorin föreslås från
     födelseåret i organisationsnumret. Är R42 under 1 000 kr blir R43 0, eftersom inga egenavgifter tas ut.
     Användaren väljer också förenklat eller vanligt årsbokslut. Förslaget är förenklat när omsättningen är
     högst 3 miljoner kr. Valet styr var skatteskulder hamnar i NE-bilagan, se nedan.
4. **Granska**: verifikationerna som bokförs och det som händer första dagen nästa år.
5. **Slutför**: allt i en enda transaktion, se nedan.

**När bokslutet slutförs** (`complete`) bokförs detta, daterat årets sista dag i serie B. Används B redan
i året till annat, till exempel efter en import, väljs nästa lediga bokstav.
1. Avskrivningar (78xx / 12x9)
2. Periodiseringar, semesterlöneskuld och lager
3. Särskild löneskatt på pensionskostnader: 7533 / 2514 (aktiebolag) eller 7533 / 2018 (enskild firma, där
   ägaren betalar skatten)
4. Aktiebolag: återföring av periodiseringsfonder (21xx / 8819), årets avsättning (8811 / 21xx) och
   bolagsskatt (8910 / 2512)
5. Årets resultat: 8999 mot 2099 (aktiebolag) eller 2019 (enskild firma)

Sedan händer följande:
- Året stängs (`is_closed`), alla verifikationer låses och perioden låses t.o.m. sista dagen.
- Nästa år skapas om det saknas, och dess IB sätts från årets UB.
- Första dagen nästa år återförs periodiseringarna och resultatet förs om: 2099 → 2098 (aktiebolag) eller
  2011–2019 → 2010 (enskild firma).
  Har användaren redan flyttat något för hand på nästa år bokförs bara det som återstår (`moved_in_next_year`).
- Till sist kontrolleras att nästa års IB är lika med årets UB.

**Kontantmetoden:** obetalda kund- och leverantörsfakturor bokförs per faktura på årets sista dag. Det görs
med en åtgärd i steg 1. Saknas ett standardkonto som behövs bokförs ingenting, som för andra fakturor. Momsen hör till årets sista momsperiod, så det ska göras före den sista
momsdeklarationen. När fakturan betalas nästa år bokförs betalningen mot 1510/2440, eftersom fakturan redan
är bokförd.

**Efter bokslutet:**
- Deklarationsunderlag (`declaration_service.py`):
  - Aktiebolag: INK2 (1.1/1.2 och 1.4 underlag för särskild löneskatt), INK2R (från BAS-kontona) och INK2S (från skatteberäkningen).
  - Enskild firma: NE (R1–R48, B1–B16). Fältkoderna kommer från Skatteverkets fältnamnstabeller.
    Kontona kopplas till raderna i `ne_mapping.py` enligt BAS kopplingstabell. Vid förenklat årsbokslut står
    skulder för moms, arbetsgivaravgifter och personalskatt på B14 och en momsfordran på B8 (SKV 282). Vid
    vanligt årsbokslut står de på B16, och fält 7023 kryssas.
- SRU-filer (`sru_service.py`): INFO.SRU och BLANKETTER.SRU i ISO 8859-1, för Skatteverkets e-tjänst
  Filöverföring.
- Deklaration och årsredovisning markeras som inlämnade. Då blir deadlines klara, och året kan inte öppnas
  igen.
- Aktiebolag: vinstdisposition efter årsstämman, med D 2098, K 2898 (utdelning) och K 2091 (balanseras i ny
  räkning).
- Öppna igen (admin, med motivering): bokslutets verifikationer vänds med rättelseverifikationer i båda åren.
  Periodlåset tas bort och nästa års IB följer med. Det går inte när deklarationen eller årsredovisningen är
  markerad som inlämnad, när vinstdispositionen är bokförd eller när nästa år är stängt.
- Om bokslutet gjorts i ett annat program (t.ex. ett importerat år) markeras året som stängt med `mark-closed`.
  Stängda år utan bokslut i Reknir öppnas igen av en administratör på samma sätt som andra år.
- Dokument per räkenskapsår (`fiscal_year_documents.py`): undertecknad årsredovisning, inkomstdeklaration, årsbesked,
  protokoll och övrigt. De är bilagor länkade till året (`EntityType.FISCAL_YEAR`), och länkens roll är typen. De kan
  läggas till även när året är stängt. Från ett stängt år kan bara en administratör ta bort dem. Båda loggas i
  behandlingshistoriken på räkenskapsåret, och ett år med dokument eller verifikationer kan inte raderas. Innehållet
  kontrolleras vid uppladdning, så en tom eller oläslig fil vägras.
- Stängda år är skrivskyddade. Verifikationer, konton och SIE4-import vägras. När bokslutet hanterar ett år
  ändras `is_closed` bara genom bokslutet, och ett år med slutfört bokslut kan inte tas bort.

**API Endpoints:**
- `GET /api/year-end/closings?company_id=` - Bokslutsstatus per räkenskapsår
- `GET /api/fiscal-years/{id}/closing` - Översikt: status, steg, profil, deadlines
- `POST /api/fiscal-years/{id}/closing/start` - Starta bokslutet
- `PATCH /api/fiscal-years/{id}/closing` - Spara svar (steg, periodiseringsfond, skattejusteringar, NE-uppgifter)
- `GET /api/fiscal-years/{id}/closing/checks` - Kontroller, avstämning och checklista
- `PUT /api/fiscal-years/{id}/closing/reconciliations/{account_number}` - Saldo enligt kontoutdrag
- `PUT /api/fiscal-years/{id}/closing/checklist/{key}` - Checklistpunkt (open, done, not_applicable)
- `POST /api/fiscal-years/{id}/closing/acknowledgements`, `DELETE .../acknowledgements/{code}` - Kvittera varning
- `GET/POST /api/fiscal-years/{id}/closing/cash-method-cutoff` - Kontantmetodens obetalda fakturor
- `GET/POST /api/fiscal-years/{id}/closing/adjustments`, `PATCH/DELETE .../adjustments/{adjustment_id}` - Justeringar
- `GET /api/fiscal-years/{id}/closing/tax` - Skatteberäkning
- `GET /api/fiscal-years/{id}/closing/plan` - Konteringsplan (det som bokförs)
- `GET /api/fiscal-years/{id}/closing/summary` - Sammanfattning före slutförandet
- `POST /api/fiscal-years/{id}/closing/complete` - Slutför (`{"confirm": true}`)
- `POST /api/fiscal-years/{id}/closing/reopen` - Öppna igen (admin, `{"reason": "..."}`)
- `POST /api/fiscal-years/{id}/closing/appropriation` - Vinstdisposition (`meeting_date`, `dividend`)
- `PUT /api/fiscal-years/{id}/closing/filed` - Markera deklaration eller årsredovisning som inlämnad
- `GET /api/fiscal-years/{id}/closing/declaration` - Deklarationsunderlag
- `GET /api/fiscal-years/{id}/closing/declaration/sru/{info|blanketter}` - SRU-filer
- `GET/POST /api/fiscal-years/{id}/documents`, `DELETE .../documents/{attachment_id}` - Årets dokument
- `POST /api/fiscal-years/{id}/mark-closed` - Markera som stängt (bokslutet gjort i ett annat program)

**Routes:**
- `/year-end` - Bokslut (sidomenyn). Översikten visar ett kort när ett år är slut men inte stängt.
- `/settings` - Fliken Räkenskapsår visar bokslutsstatus per år, med Gör bokslut, Fortsätt bokslut,
  Visa bokslut och Markera som stängt.

**Inte med ännu:**
- K2-årsredovisning
- expansionsfond, räntefördelning och egna pensionspremier (enskild firma). Negativ räntefördelning är
  tvingande, och guiden hänvisar till Skatteverkets hjälpblankett SKV 2196
- en lista över periodiseringsfonder per år för enskild firma
- skattereglernas gräns för avskrivning (30- och 20-procentsregeln). Med fem års avskrivning håller sig planen under
  gränsen, men kortare tid eller en försäljning med stor förlust kan hamna över utan att Reknir varnar
- nedskrivningar i anläggningsregistret. De bokförs i steg 2 med Annan justering (7730/1228)
- handelsbolag och föreningar

NE-rad R3 (bil- och bostadsförmån) fyller Reknir inte i. Uppgifter som inte finns i bokföringen anges i steg 3:
underskott från förra året (R24), återförda periodiseringsfonder (R32), förra årets avdrag för egenavgifter (R40)
och påförda egenavgifter (R41). R24 och R40 hämtas från förra årets bokslut om det gjordes i Reknir.

## Standardkonfigurationer

### Bankkonto
**Konto 1930** används som standard för alla betalningar:
- Utläggsbetalningar
- Fakturainbetalningar
- Leverantörsfakturabetalningar

### Standardkonton
Systemet använder default accounts för automatisk bokföring:
- `ACCOUNTS_RECEIVABLE` - Kundfordringar (1510)
- `ACCOUNTS_PAYABLE` - Leverantörsskulder (2440)
- `VAT_OUTGOING_25` - Utgående moms 25% (2611)
- `VAT_OUTGOING_12` - Utgående moms 12% (2621)
- `VAT_OUTGOING_6` - Utgående moms 6% (2631)
- `VAT_INCOMING_25` - Ingående moms 25% (2641)
- `VAT_INCOMING_12` - Ingående moms 12% (2642)
- `VAT_INCOMING_6` - Ingående moms 6% (2645)
- `REVENUE_25` - Intäkt med 25% moms (3001)
- `REVENUE_12` - Intäkt med 12% moms (3002)
- `REVENUE_6` - Intäkt med 6% moms (3003)
- `REVENUE_0` - Intäkt utan moms (3100)
- `EXPENSE_DEFAULT` - Standardkostnad (6570)

Fakturor bokförs aldrig utan ett konto som behövs. Är inget standardkonto valt, eller saknas det valda kontot i årets
kontoplan, bokförs ingenting och användaren får veta vad som ska väljas (`require_default_account`). Reknir lägger inte
till kontot själv. En fakturaverifikation där debet och kredit skiljer sig vägras också (`_balance` i `invoice_service.py`).
Ett `BookingError` blir svar 400 med texten till användaren.

## Arbetsflöden

### Workflow 1: Färdigställ kundfaktura
1. Skapa faktura (Draft)
2. Lägg till fakturarader med moms
3. Klicka "Färdigställ och bokför" (kontantmetoden: "Färdigställ", bokförs vid betalning)
   - Skapar verifikation
   - Status → Issued
   - Debiterar kundfordringar
   - Krediterar intäkter och moms
4. Ladda ner PDF:en och skicka den till kunden. Reknir skickar ingen e-post
5. När kunden betalar: "Markera som betald"
   - Skapar betalningsverifikation
   - Status → Paid
   - Debiterar bankkonto 1930
   - Krediterar kundfordringar

### Workflow 2: Betala Leverantörsfaktura
1. Registrera leverantörsfaktura (Draft)
2. Lägg till fakturarader
3. Klicka "Bokför"
   - Skapar verifikation
   - Status → Sent
   - Debiterar kostnader och ingående moms
   - Krediterar leverantörsskulder
4. När betald: "Markera som betald"
   - Skapar betalningsverifikation
   - Status → Paid
   - Debiterar leverantörsskulder
   - Krediterar bankkonto 1930

### Workflow 3: Hantera Personalutlägg
1. Anställd skapar utlägg (Draft)
2. Laddar upp kvitto
3. Klickar "Skicka in för godkännande" (Submitted)
4. Chef godkänner (Approved)
5. Ekonomi klickar "Bokför"
   - Skapar verifikation
   - Debiterar kostnader och moms
   - Krediterar anställdas skuld 2890
6. När utbetald: "Markera som utbetald"
   - Skapar betalningsverifikation
   - Status → Paid
   - Debiterar anställdas skuld
   - Krediterar bankkonto 1930

## Viktiga Services

### `/backend/app/services/invoice_service.py`
- `create_invoice_verification()` - Bokför kundfaktura
- `create_invoice_payment_verification()` - Bokför fakturainbetalning
- `create_supplier_invoice_verification()` - Bokför leverantörsfaktura
- `create_supplier_invoice_payment_verification()` - Bokför leverantörsfakturabetalning

### `/backend/app/services/expense_service.py`
- `create_expense_verification()` - Bokför utlägg
- `create_expense_payment_verification()` - Bokför utläggsbetalning

### `/backend/app/services/default_account_service.py`
- `get_default_account()` - Hämta standardkonto
- `require_default_account()` - Samma, men `BookingError` med en förklaring om kontot saknas
- `require_revenue_account()`, `require_vat_outgoing_account()` - Intäktskonto och utgående momskonto för momssatsen

### `/backend/app/services/backup_service.py`
- `create_backup()` - Skapar systembackup (.tar.gz): pg_dump, alla uppladdade filer och manifest med checksummor
- `verify_sql_backup()` - Kontrollerar en .tar.gz-backup mot manifestets checksummor
- `create_json_backup()` - Skapar det portabla JSON-arkivet (.zip)
- `list_backups()` - Listar alla tillgängliga backuper med metadata
- `enforce_retention(max_backups)` - Raderar äldsta backuper om antal överstiger max
- `BACKUP_DIR` - Sökväg till backup-katalogen

### `/backend/app/services/backup_scheduler.py`
- `backup_scheduler_loop()` - Asyncio background task för schemalagda backuper
- `signal_reconfigure()` - Väcker schedulern vid ändrade inställningar

### `/backend/app/services/restore_service.py`
- `restore_from_archive()` - Återställer hela systemet från ett backup-arkiv
- `RestoreError` - Exception för restore-fel
- Validerar arkivintegritet och schemakompatibilitet
- All-or-nothing: om validering misslyckas bevaras produktion orörd

### `/backend/app/services/pdf_service.py`
- `generate_invoice_pdf()` - Genererar PDF från faktura med Jinja2-mall och WeasyPrint
- `save_invoice_pdf()` - Sparar genererad PDF till disk

### `/backend/app/services/year_end_closing_service.py`
- `run_checks()` - Bokslutets kontroller (stoppar, varning, ok)
- `build_plan()` - Konteringsplanen: det som bokförs när bokslutet slutförs och första dagen nästa år
- `complete()` / `reopen()` - Slutför bokslutet, eller öppna året igen
- `book_cutoff()` - Kontantmetodens obetalda fakturor vid årsskiftet
- `book_appropriation()` - Vinstdisposition efter årsstämman (aktiebolag)

### `/backend/app/services/fixed_asset_service.py`
- `plan()` / `register_for_year()` - Avskrivningsplan och registret per räkenskapsår
- `reconcile()` - Avstämning mellan register och huvudbok
- `dispose()` - Försäljning eller utrangering

### `/backend/app/services/declaration_service.py` och `sru_service.py`
- `declaration()` - INK2/INK2R/INK2S (aktiebolag) eller NE (enskild firma) från bokslutet
- `info_sru()` / `blanketter_sru()` - SRU-filerna

### `/backend/app/services/fiscal_year_service.py`
- `copy_chart_of_accounts()` - Kopiera kontoplanen till ett nytt år
- `carry_opening_balances()` - Sätt IB från föregående års UB
- `ensure_next_fiscal_year()` - Skapa nästa år om det saknas

## Databasschema

### Viktiga Tabeller
- `companies` - Företag
- `fiscal_years` - Räkenskapsår
- `accounts` - Kontoplan
- `verifications` - Verifikationer
- `transaction_lines` - Transaktionsrader (dubbel bokföring)
- `invoices` - Kundfakturor
- `invoice_lines` - Fakturarader
- `supplier_invoices` - Leverantörsfakturor
- `supplier_invoice_lines` - Leverantörsfakturarader
- `expenses` - Utlägg
- `customers` - Kunder
- `suppliers` - Leverantörer
- `default_accounts` - Standardkonton
- `posting_templates` - Konteringsmallar
- `posting_template_lines` - Konteringsmallrader
- `fixed_assets` - Anläggningsregister
- `fixed_asset_depreciations` - Bokförd avskrivning per tillgång och räkenskapsår
- `year_end_closings` - Bokslut, ett per räkenskapsår (status, svar, verifikationer, inlämnat)
- `year_end_adjustments` - Bokslutets justeringar (periodiseringar, lager, semesterlöneskuld)
- `year_end_reconciliations` - Saldo enligt kontoutdrag per konto
- `year_end_checklist_items` - Checklistans punkter
- `year_end_closing_events` - Händelser: startat, slutfört, öppnat igen (med motivering), inlämnat
- `backup_schedule` - Schemaläggning av automatiska backuper (single-row)
- `ai_settings` - AI-assistentens konfiguration (single-row)
- `chat_sessions` - Chattsessioner per användare
- `chat_messages` - Chattmeddelanden (cascade delete med session)
- `ai_uploads` - Temporära filer för AI-chatten

### Enum Types
- `InvoiceStatus`: draft, sent, paid, partial, overdue, cancelled
- `ExpenseStatus`: draft, submitted, approved, paid, rejected
- `AccountType`: asset, liability, equity, revenue, expense
- `AccountingBasis`: accrual, cash
- `VATReportingPeriod`: monthly, quarterly, yearly
- `PaymentType`: bankgiro, plusgiro, bank_account
- `CompanyForm`: limited_company, sole_trader
- `ClosingStatus`: in_progress, completed, closed_elsewhere

## Utveckling

### Starta utvecklingsmiljö
```bash
cp .env.dev.example .env   # första gången – väljer dev-stacken via COMPOSE_FILE
docker compose up
```

### Backend körs på
- http://localhost:8000
- API docs: http://localhost:8000/docs

### Frontend körs på
- http://localhost:5173

### Kör migrationer
```bash
docker compose exec backend alembic upgrade head
```

### Skapa ny migration
```bash
docker compose exec backend alembic revision --autogenerate -m "beskrivning"
```

## Filuppladdning

### Bilagor (Attachments)
Systemet använder en generell attachment-hantering för alla typer av bilagor:
- Hanteras via `/api/attachments/` endpoints
- Kan länkas till verifikationer, leverantörsfakturor, utlägg, räkenskapsår etc.
- Det som är länkat till en leverantörsfaktura eller ett utlägg länkas också till verifikationen, både när den bokförs (även i bokslutet) och
  när en fil läggs till efteråt (`copy_attachments_to_verification` och `link_to_verification` i `invoicing_service.py`).
  Tas filen bort från utlägget eller fakturan ligger den kvar på verifikationen
- Är verifikationen i en låst period (eller ett stängt år) går filen inte att ta bort, varken från verifikationen eller från
  utlägget eller fakturan. Att lägga till går i en låst period. Den egna fakturans PDF (`ARCHIVED_PDF`) går aldrig att ta bort.
  Reglerna finns i `removal_refused` i `invoicing_service.py`, och listan över bilagor har med svaret (`removal_refused`),
  så att rutan (`components/RemoveAttachmentDialog.tsx`) kan säga varför i stället för att fråga
- Format: JPG, JPEG, PNG, PDF, GIF
- Unika filnamn: UUID

### Företagslogotyper
- Lagrad i: `/app/uploads/logos/`
- Docker volume: `./uploads:/app/uploads`
- Format: PNG, JPEG
- Max storlek: 5MB
- Unika filnamn: `{company_id}_{uuid}.{ext}`
- Visas på faktura-PDF

## Säkerhet & Validering

### Backend
- Pydantic validering av all input
- SQLAlchemy ORM för SQL-injektion-skydd
- Enum-validering för statusar
- Foreign key constraints
- Decimal precision för monetära värden

### Frontend
- TypeScript för type safety
- Form validering
- File type validering vid uppladdning
- Bekräftelsedialoger för kritiska åtgärder

## Redigeringsbegränsningar

### Fakturor
- ❌ Kan inte redigera efter att den är betald
- ✅ Kan redigera innan betalning
- ❌ Bara utkast kan raderas. Makulerade fakturor ligger kvar, så att numret inte används igen

### Utlägg
- ❌ Kan inte redigera efter bokföring (har verification_id)
- ❌ Kan inte redigera efter betalning
- ✅ Kan redigera i status draft eller submitted

### Verifikationer
- ❌ Kan inte redigera låsta verifikationer
- ✅ Kan redigera olåsta verifikationer

### Räkenskapsår
- ❌ I ett stängt år går det inte att bokföra, ändra konton eller importera SIE4
- ❌ Ett år som stängts genom bokslutet kan bara öppnas igen under Bokslut (admin, med motivering), och inte
  efter att deklarationen eller årsredovisningen markerats som inlämnad

## Git Workflow

Alla ändringar görs på feature branches:
- `claude/fix-momsrapport-reknir-*`
- `claude/momsrapport-merged-*`

### Committing
```bash
git add .
git commit -m "Beskrivning av ändring"
git push -u origin branch-name
```

## API Authentication
Systemet använder JWT-baserad autentisering med stöd för flera användare och roller.

**Autentiseringsflöde:**
1. Användaren loggar in via `POST /api/auth/login` med email och lösenord
2. Systemet returnerar en JWT-token (giltig i 7 dagar)
3. Token skickas med i Authorization-header: `Bearer <token>`

**Roller:**
- **Admin**: Full tillgång till alla företag och användarhantering
- **Regular User**: Tillgång endast till tilldelade företag

**Autentiseringskrav:**
- Alla API-endpoints (utom login/register) kräver giltig JWT-token
- Företagsspecifika endpoints kontrollerar även att användaren har tillgång till företaget

Se [AUTH_SETUP.md](AUTH_SETUP.md) för detaljerad dokumentation.

## Framtida Förbättringar

### Planerade Funktioner
- [x] Användarautentisering och roller (implementerat)
- [x] Multi-company support (implementerat)
- [ ] Automatiska påminnelser för förfallna fakturor
- [ ] Bankkontointegrationer (BankID, Open Banking)
- [ ] Lönehantering
- [ ] Budgetering och prognoser
- [ ] Dashboard med nyckeltal
- [ ] PDF-export av rapporter
- [ ] E-postutskick av fakturor
- [ ] Automatisk momsredovisning
- [x] Bokslut och årsbokslut (aktiebolag och enskild firma; K2-årsredovisning återstår)
- [ ] Integration av konteringsmallar med faktura/utlägg-workflows
- [ ] Automatisk matchning av banktransaktioner

### Tekniska Förbättringar
- [ ] Caching (Redis)
- [ ] Bakgrundsjobb för tunga operationer (Celery)
- [ ] Fulltext-sökning (Elasticsearch)
- [ ] Audit log för alla ändringar
- [x] Backup och disaster recovery (implementerat v1.3.0)
- [ ] Prestanda-optimering av stora datamängder
- [ ] WebSocket för realtidsuppdateringar

## Support & Dokumentation

### Svensk Bokföring
- BAS-kontoplan: https://www.bas.se/
- Bokföringsnämnden: https://www.bfn.se/
- Skatteverket: https://www.skatteverket.se/

### Teknisk Dokumentation
- FastAPI: https://fastapi.tiangolo.com/
- React: https://react.dev/
- SQLAlchemy: https://docs.sqlalchemy.org/

## Licens
BSD 3-Clause License - Se LICENSE-filen i projektets rot.

## Kontakt
[Ange kontaktinformation här]

---

**Version:** 1.4.0
**Senast uppdaterad:** 2026-12-20

## Ändringslogg

### v1.4.0 (2026-12-20)
- ✅ Årsbokslut för aktiebolag och enskild firma (Bokslut, `/year-end`)
  - Guide i fem steg: kontroll, justeringar, skatt/eget kapital, granska och slutför
  - Periodiseringar, semesterlöneskuld, varulager, avskrivningar, periodiseringsfond och skatt bokförs som verifikationer
  - Underlag för INK2 och NE samt SRU-filer till Skatteverket
  - Årets resultat förs till nästa år, med ingående balanser. En administratör kan öppna ett slutfört bokslut igen
- ✅ Anläggningsregister med avskrivningsplan, försäljning och utrangering (`/fixed-assets`)
- ✅ Bolagsform på företaget, som styr bokslut, deklaration och deadlines
- ✅ Fix: företagslistan laddas när en användare loggar in
- Databasmigreringar: 033–037

### v1.3.5 (2026-11-17)
- ✅ Inställningarna uppdelade i tre
  - Företagsinställningar: företag, räkenskapsår med periodlåsning, konteringsmallar, import/export, bilagor, historik
  - Systeminställningar (admin): alla företag, nytt företag, import av företagsarkiv, backup, AI-assistent
  - Mitt konto: profil, lösenord och delad vy, via namnet längst ned i sidomenyn
  - Endast administratörer kan skapa företag (`POST /api/companies/`)
- ✅ Enhetlig knappstil på alla sidor
- Ändringar sedan v1.3.4:
  - ✅ Systembackup med pg_dump av hela databasen och alla uppladdade filer, med checksummor; en äldre backup lyfts med migreringarna vid återställning
  - ✅ Portabelt arkiv (JSON + filer) för export/import av enskilda företag och för hela systemet med `backup --json`
  - ✅ Momsdeklarationen: alla rutor i SKV 4700 från BAS-konton
  - ✅ Bokio-import till företagsarkiv
  - ✅ Tjänstekonton för API-åtkomst
  - ✅ Bokföringsregler: rättelseverifikationer, numrering per räkenskapsår, periodlåsning, luckor och behandlingshistorik, även i arkivet
  - ✅ Deadlinekalender på översikten: moms, INK2, årsredovisning och årsstämma
  - ✅ Självbetjäning för konto och lösenordsåterställning utan e-post
  - ✅ Konfigurerbara portar och compose-inställningar via `.env`, fixar för produktionsdrift
  - ✅ AI-assistenten: PDF-till-bild för visionsmodeller
  - ✅ Fix: momsredovisningsverifikationer i momsrapporten, XML-export av momsdeklarationen, radering av företag, Alembic med tom databas-URL

### v1.3.4 (2026-04-14)
- ✅ AI-assistent med Ollama-integration
  - Chattbaserad bokföringsassistent med SSE-streaming
  - 20 läsverktyg + 11 skrivverktyg via intern API-klient
  - Skrivverktyg öppnar befintliga formulär med förpopulerade fält
  - Admin-inställningar: on/off, Ollama URL/modell, systemprompt
  - Sessionshantering per användare och företag
  - Svensk systemprompt med stöd för kontant- och faktureringsmetoden
- ✅ Fix: Dashboard-modal visar nu både intäkter och kostnader i blandade verifikationer

### v1.3.3 (2026-04-06)
- ✅ Schemalagda automatiska backuper med konfigurerbart intervall och retention
- ✅ Radering av backuper
- ✅ Förbättrad konfiguration: env-variabler istället för hårdkodade credentials i docker-compose
- ✅ Borttagen separat Docker backup-container (ersatt av inbyggd scheduler)

### v1.3.2 (2026-02-08)
- ✅ Förbättrad SIE4-import med förhandsgranskning
  - Ny preview-endpoint analyserar SIE4-filer innan import
  - Automatisk skapande av räkenskapsår från #RAR 0
  - Blockerande fel vid överlappande räkenskapsår
  - Ny SIE4ImportModal med multi-steg-flöde: upload → preview → import → resultat
  - Visar räkenskapsårsinfo, antal konton/verifikationer, fel och varningar
  - Kräver inte längre förval av räkenskapsår (filen bestämmer)

### v1.3.0 (2026-02-05)
- ✅ Komplett backup- och restore-system
  - Backend-tjänster: `backup_service.py` och `restore_service.py`
  - CLI-kommandon: `backup create`, `backup list`, `backup restore`
  - REST API: skapa, lista, ladda ner, återställa backuper
  - Backup-arkiv (.tar.gz) med databas-dump, bilagor och metadata
- ✅ Backup/restore GUI i Inställningar
  - Wizard-modal med 5 steg (källa → välj → bekräfta → progress → resultat)
  - Kalenderbaserad backup-väljare med prickar på dagar med backuper
  - Snabbåtkomst-chips för de 3 senaste backuperna
  - Restore från server eller via filuppladdning
  - Nätverksfel-hantering vid DB-byte (auto-reload)
- ✅ Fix: Logotypvisning i inställningar (blob URL via axios istället för img src)
- ✅ Fix: Drag-and-drop-sortering av konteringsmallar (undvik mutation av React state)

### v1.2.0 (2025-12-02)
- ✅ Fullständigt stöd för flera räkenskapsår med separata kontoplaner
- ✅ Automatisk kopiering av kontoplan mellan räkenskapsår med korrekt balansering
  - Balanskonton (Asset, Equity/Liability) får ingående saldo från föregående års utgående saldo
  - Resultatkonton (Revenue, Cost) nollställs inför nytt år
- ✅ Varje konto är unikt per räkenskapsår med egen `fiscal_year_id`
- ✅ Konteringsmallar fungerar över räkenskapsår genom kontonummer-mappning
- ✅ Default accounts översätts automatiskt till rätt räkenskapsår
- ✅ Frontend automatiserar kopiering av kontoplan vid skapande av nytt räkenskapsår
- ✅ Förbättrad dokumentation för räkenskapsår-hantering

### v1.1.0 (2025-11-30)
- ✅ Konteringsmallar med formelbaserade beräkningar
- ✅ Företagslogotyp upload och PDF-integration
- ✅ Automatisk VAT-nummer beräkning
- ✅ Flikbaserad inställningssida
- ✅ Förbättrad faktura-PDF mall
- ✅ Etiketter på fakturarader

### v1.0.0 (2025-01-11)
- Initial release med grundläggande bokföringsfunktioner
