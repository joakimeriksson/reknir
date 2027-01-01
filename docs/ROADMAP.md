# REKNIR - Utvecklingsplan

## Nuläge (v1.4.0 - December 2026)
✅ Komplett bokföringssystem med dubbel bokföring
✅ Kundfakturor med PDF och betalningshantering
✅ Leverantörsfakturor med bilagor och betalning
✅ Personalutlägg med godkännandeflöde och kvittouppladdning
✅ Verifikationer med automatisk numrering och sökfiltrering
✅ Momsrapportering med XML-export till Skatteverket
✅ SIE4 import/export med förhandsvisning och validering
✅ BAS-kontoplan (BAS 2024, 61 konton)
✅ Kund- och leverantörsregister
✅ Konteringsmallar med formelstöd
✅ Räkenskapsår-stöd med kontoplan per år
✅ Automatisk kopiering av kontoplan mellan år
✅ Företagsinställningar med logotypuppladdning
✅ Automatisk VAT-nummer beräkning
✅ Standardkonton
✅ Balansräkning och resultaträkning
✅ Månatlig statistik och rapporter
✅ Backup och restore med GUI (kalendervy, uppladdning, server-restore)
✅ PDF-export av rapporter (Balansrapport, Resultaträkning, Huvudbok — momsrapport saknas)
✅ Sorterbara kolumner i listor
✅ Strukturerad betalningsinformation på företag och faktura
✅ Arkiverade PDF:er för bokföringscompliance
✅ Hantering av olänkade bilagor
✅ Bokslut för aktiebolag och enskild firma, med underlag och SRU-filer till deklarationen
✅ Anläggningsregister med avskrivningar
✅ Kundreskontra, leverantörsreskontra och kassaflöde per månad
✅ Periodlås, rättelseverifikationer och behandlingshistorik
✅ Deadlines för moms, deklaration och årsredovisning på översikten
✅ AI-assistent och MCP-server, med förslag som en person godkänner

---

## Fas 1: Förbättringar & Stabilisering (v1.1-1.2)
**Prioritet: HÖG | Komplexitet: LÅG-MEDEL**

### 1.1 UX & Användbarhet
- [x] **Dashboard med verkliga siffror**
  - Dagens/månadens intäkter och kostnader
  - Förfallna fakturor
  - Väntande utlägg för godkännande
  - Likvida medel (banksaldo)
  - Graf över kassaflöde

- [ ] **Förbättrad sökning & filtrering**
  - Globalsök över fakturor, verifikationer, kunder
  - Sparade filter/vyer
  - [x] Sortering på alla kolumner
  - [x] Sökfiltrering på verifikationer
  - Datumintervall-väljare

- [ ] **Batch-operationer**
  - Markera flera fakturor som betalda samtidigt
  - Exportera flera fakturor till PDF
  - Bulk-import av leverantörsfakturor

- [ ] **Notifikationer**
  - [x] Förfallna fakturor (på översikten)
  - [x] Utlägg som väntar på godkännande (på översikten)
  - [ ] Lågt saldo på bankkonto
  - [x] Kommande momsredovisning (på översikten)

### 1.2 Rapporter & Export
- [x] **Momsrapportering**
  - Automatisk periodindelning (månad/kvartal)
  - Jämförelse mellan perioder
  - XML-export till Skatteverket
- [ ] **PDF-export av rapporter**
  - [ ] Momsrapport som PDF
  - [x] Balansräkning som PDF
  - [x] Resultaträkning som PDF
  - [x] Huvudbok som PDF
- [ ] **Excel-export**
  - Verifikationslista
  - Fakturalistor
  - Kontoutdrag
- [ ] **Konton för försäljning utan moms**
  - Standardkontot för 0 % moms är 3106, som är försäljning av varor till andra EU-länder (ruta 35). Momsfri försäljning
    i Sverige hör hemma i ruta 42
  - Momsrapporten har 3106 som momsfri och 3108 som momspliktig EU-försäljning. I BAS är det tvärtom
- [ ] **Köp från utlandet**
  - Tjänster och varor från länder utanför EU (ruta 22 och importmoms) bokförs för hand
  - Varor från EU med kontantmetoden: momsen hör till perioden för leveransen eller fakturan, men bokförs när fakturan
    betalas. Förslagen varnar för det
- [ ] **Leverantörsfaktura utan valt konto**
  - Raden hamnar på 6570, som heter Bankkostnader i BAS. Formuläret kallar det ”Övriga externa tjänster”
- [ ] **Kreditfaktura**
  - En faktura som kunden redan har fått ska normalt rättas med en kreditfaktura. Reknir kan makulera fakturan och rätta
    bokföringen, men inte skapa kreditfakturan
- [ ] **Text om momsundantag på kundfakturor**
  - Ett företag som är momsbefriat ska ange på fakturan att försäljningen är undantagen från momsplikt
  - Tills dess kan texten skrivas i fältet Meddelande

### 1.3 Data & Säkerhet
- [x] **Backup-funktionalitet** (v1.3.0)
  - [x] Automatiska backuper (cron-baserat) *(databas och alla filer)*
  - [x] Manuell backup/restore via GUI
  - [x] Export av hela databasen (databas + bilagor i .tar.gz)
  - [x] Kalenderbaserad backup-väljare
  - [x] Restore från server eller filuppladdning
  - [x] CLI-stöd (`backup create`, `backup list`, `backup restore`)
  - [x] Metadata per backup (version, schema, storlek)

- [x] **Audit log** (v1.3.5)
  - [x] Logga ändringar: vem, när och vad
  - [x] Visa ändringshistorik per verifikation, och för hela företaget under Företagsinställningar
  - [x] Spårbarhet för revision
  - [ ] Logga när ett underlag tas bort från en verifikation i en öppen period

- [ ] **Datavalidering**
  - [x] Obalanserade verifikationer vägras
  - [x] Kontroll av momssatser på kundfakturor
  - [ ] Kontroll av momssatser på leverantörsfakturor från Sverige
  - [x] Kontroller vid bokslut
  - [ ] Kontroller när en period låses

---

## Fas 2: Automatisering & Integration (v2.0)
**Prioritet: MEDEL | Komplexitet: MEDEL-HÖG**

### 2.1 Bankintegration
- [ ] **Öppna Banken API**
  - Hämta banktransaktioner automatiskt
  - Automatisk avstämning
  - Föreslå bokföring baserat på historik

- [ ] **Bank reconciliation**
  - Matcha banktransaktioner mot fakturor
  - Hantera differenser
  - Rapportera avstämningsresultat

### 2.2 E-fakturahantering
- [ ] **Peppol/BIS Billing**
  - Skicka e-fakturor
  - Ta emot e-fakturor
  - Automatisk parsning och registrering

- [ ] **E-postutskick**
  - Skicka fakturor via e-post
  - Påminnelser för förfallna fakturor
  - Betalningsbekräftelser

### 2.3 OCR & AI
- [x] **AI-assistent med Ollama** (v1.3.4)
  - Chattbaserad bokföringsassistent med lokal LLM
  - Läser och analyserar bokföringsdata via verktyg
  - Föreslår konteringar och öppnar formulär med förpopulerade fält
  - Admin-konfigurerbar (modellval, systemprompt)

- [x] **MCP-server för AI-program**
  - Läser bokföringen med en egen behörighet per AI, och känner till bolagsform, moms och bokföringsmetod
  - Guider för kvitto, leverantörsfaktura, kundfaktura, månadsavstämning och momskontroll
  - [x] Förslag från AI:n som en person godkänner i Reknir, även köp från andra EU-länder
  - [x] Fungerar med alla AI-program som kan skicka en nyckel, till exempel Claude, Codex och Gemini CLI
  - [x] Inloggning med OAuth i stället för en nyckel, som ChatGPT på webben och Gemini-appen kräver
  - [ ] Client ID Metadata Documents, som ska ersätta den automatiska registreringen (DCR) i MCP-standarden. DCR finns
    kvar i standarden till tidigast juli 2027, och Google kräver den. Reknir måste då hämta uppgifter från en adress
    som programmet anger, vilket behöver skyddas mot att användas för att nå det egna nätverket
  - [ ] Godkänna flera förslag på en gång

- [x] **Läsning av leverantörsfakturor** (med AI-assistenten eller ett AI-program)
  - [x] Läsa fakturan från PDF eller bild
  - [x] Hämta ut belopp, datum och leverantör
  - [x] Föreslå kontering

- [ ] **Smart konteringsförslag**
  - ML-baserade förslag baserat på historik
  - Lär av tidigare bokföringar
  - Autokomplettering av beskrivningar

### 2.4 Återkommande transaktioner
- [ ] **Återkommande fakturor**
  - Skapa fakturaserier (månad/år)
  - Automatisk generering och utskick
  - Hantera prenumerationer

- [ ] **Återkommande utgifter**
  - Registrera fasta kostnader (hyra, el, etc.)
  - Automatisk bokföring
  - Påminnelser om förfallodatum

---

## Fas 3: Företagstillväxt (v3.0)
**Prioritet: MEDEL | Komplexitet: MEDEL**

### 3.1 Användarhantering
- [x] **Multi-user support** (implementerat)
  - Flera användare per företag
  - Roller och behörigheter (Admin, Regular User)
  - JWT-baserad autentisering

- [ ] **Godkännandeflöden**
  - Konfiguerbara godkännandesteg
  - [x] Godkännande av utlägg
  - [ ] Attestering av fakturor
  - E-postsignering av dokument

### 3.2 Multi-company
- [x] **Flera företag per användare** (implementerat)
  - Växla mellan företag
  - [ ] Konsoliderade rapporter
  - [ ] Delade kunder/leverantörer

### 3.3 Projektredovisning
- [ ] **Projekt & uppdrag**
  - Skapa projekt med budget
  - Koppla kostnader och intäkter till projekt
  - Projektrapporter och lönsamhet

- [ ] **Tidrapportering**
  - Registrera arbetad tid
  - Fakturera baserat på tid
  - Integrering med projekt

### 3.4 Lager & Produkter
- [ ] **Produktregister**
  - Artikelnummer och beskrivningar
  - Priser och momssatser
  - Snabbare fakturering

- [ ] **Lagerhantering (basic)**
  - In- och utleveranser
  - Lagersaldo
  - Lagervärdering

---

## Fas 4: Avancerade funktioner (v4.0)
**Prioritet: LÅG | Komplexitet: HÖG**

### 4.1 Lön & Personal
- [ ] **Grundläggande lönehantering**
  - Löneutbetalningar
  - Skatteavdrag
  - Arbetsgivaravgifter

- [ ] **Semesterhantering**
  - Semesterlöneskuld
  - Periodisering
  - Upplupen semesterlön

### 4.2 Avancerad ekonomistyrning
- [ ] **Budgetering**
  - Skapa budgetar per konto/projekt
  - Jämförelse budget vs utfall
  - Prognoser

- [ ] **Kassaflödesanalys**
  - [x] Kassaflöde per månad ur bokföringen
  - Framtida kassaflöde baserat på fakturor
  - Likviditetsprognos
  - Betalningsplanering

- [ ] **Nyckeltal & KPI:er**
  - Soliditet, likviditet, lönsamhet
  - Rörelseresultat
  - Anpassningsbara dashboards

### 4.3 Årsbokslut
- [ ] **Periodavslut**
  - [x] Låsa perioder
  - Avstämningsrutiner
  - Period-checklistor

- [x] **Årsbokslut** (guide under Bokslut för aktiebolag och enskild firma)
  - [x] Avskrivningar (anläggningsregister)
  - [x] Periodiseringar
  - [x] Bokslutsdispositioner (periodiseringsfond) och bolagsskatt
  - [x] Avstämning och checklista per år
  - [ ] Årsredovisning enligt K2
  - [ ] Enskild firma: räntefördelning, expansionsfond och egna pensionspremier (NE R30–R31, R36–R39)
  - [ ] Enskild firma: lista över periodiseringsfonder per år, med påminnelse om återföring
  - [ ] Aktiebolag: aktieförsäljning och utdelning (INK2S 4.5b, 4.7, 4.8), skattemässig avskrivning på byggnader (4.9),
        överavskrivningar och bilagorna N3B och N12 (bokslutet varnar för det mesta av det här men räknar inte på det)
  - [ ] Skattereglernas gräns för avskrivning på inventarier (30- och 20-procentsregeln), med varning när bokföringen
        drar av mer. En försäljning med stor förlust kan i dag hamna över gränsen utan varning
  - [ ] Avskrivning med så mycket som skattereglerna tillåter: överavskrivningar 2153/8853 (aktiebolag) och gemensam
        avskrivning för alla inventarier (enskild firma)
  - [ ] Anläggningsregister: immateriella tillgångar (1090/1099/7810) och ombyggnad av hyrd lokal (1120/1129/7840)
        med egna konton för vinst och förlust, nedskrivningar, och ändrad livslängd efter bokförd avskrivning
  - [ ] Periodiseringar: balanskonto efter typ av kostnad (1710, 1720, 1730, 1740, 2960), 7290 för tjänstemäns
        semesterlöneskuld och förslag från datum i fakturor
  - [ ] Omräkning av valutakonton, kundfordringar och leverantörsskulder till balansdagens kurs
  - [ ] Regler enligt K3, och kontoplanen i BAS 2026 (datorer på 1224 och bilar på 1226)

- [ ] **Skattedeklarationer**
  - [x] Underlag till INK2, INK2R och INK2S (aktiebolag) och NE (enskild firma)
  - [x] Export till Skatteverket som SRU-filer (Filöverföring)
  - Förenklad eller fullständig deklaration
  - K-rapporter

### 4.4 Analyser & BI
- [ ] **Avancerad analys**
  - [x] Drill-down från huvudboken och översiktens graf till verifikationen
  - [ ] Drill-down från balans- och resultaträkningen
  - [x] Jämförelse med året före i resultaträkningens PDF
  - [ ] Jämförelse mellan år i de andra rapporterna
  - Trendanalyser

- [ ] **Grafiska rapporter**
  - Interaktiva dashboards
  - Exporterbara grafer
  - Custom reports

---

## Tekniska förbättringar

### Performance
- [ ] **Caching (Redis)**
  - Cachea rapporter och aggregeringar
  - Session-hantering
  - [x] Rate limiting (i nginx, utan Redis)

- [ ] **Databasoptimering**
  - [x] Index på ofta använda fält
  - Query-optimering
  - Partitionering av stora tabeller

- [ ] **Frontend-optimering**
  - Lazy loading av komponenter
  - Virtual scrolling för stora listor
  - Service worker för offline-funktionalitet

### Arkitektur
- [ ] **Bakgrundsjobb (Celery)**
  - PDF-generering i bakgrunden
  - Schemalagda jobb (rapporter, påminnelser)
  - E-postutskick

- [ ] **Message queue**
  - Asynkron kommunikation
  - Event-driven arkitektur
  - Skalbarhet

- [ ] **Microservices (optional)**
  - Separera PDF-generering
  - Separera rapportgenerering
  - API gateway

### DevOps
- [ ] **CI/CD pipeline**
  - [x] Automatiska tester (GitHub Actions)
  - Automated deployment
  - Docker orchestration (Kubernetes?)

- [ ] **Monitoring**
  - Application monitoring (Sentry)
  - Performance monitoring (New Relic/DataDog)
  - Uptime monitoring

- [ ] **Logging**
  - Centraliserad loggning (ELK stack)
  - Structured logging
  - Log rotation

---

## Prioriterad Roadmap

### Q1 2025 - Stabilisering (v1.1)
1. ~~Dashboard med verkliga siffror~~ ✅
2. Förbättrad sökning & filtrering (delvis ✅ - sortering + verifikationssök)
3. PDF-export av rapporter (delvis ✅ - Balansrapport, Resultaträkning, Huvudbok; kvar: Momsrapport)
4. ~~Backup-funktionalitet~~ ✅ (v1.3.0)
5. ~~Audit log~~ ✅ (v1.3.5)

### Q2 2025 - Användbarhet (v1.2)
1. Batch-operationer
2. Notifikationer (delvis ✅ - på översikten; kvar: lågt saldo)
3. Excel-export
4. Datavalidering (delvis ✅)
5. Förbättrad momsrapportering

### Q3 2025 - Automatisering (v2.0)
1. Återkommande fakturor
2. E-postutskick av fakturor
3. ~~Läsning av leverantörsfakturor~~ ✅ (med AI)
4. Bankintegration (basic)

### Q4 2025 - Tillväxt (v2.5)
1. ~~Multi-user support~~ ✅ (implementerat)
2. ~~Roller och behörigheter~~ ✅ (implementerat)
3. Projekt & uppdrag
4. Produktregister

### 2026 - Expansion
- ~~Multi-company~~ ✅ (implementerat)
- Lön & personal (basic)
- Budgetering
- ~~Årsbokslut~~ ✅ (implementerat)

---

## Quick Wins (Kan göras nästan omedelbart)

### UI/UX Förbättringar
- [ ] Loading states för alla API-anrop
- [ ] Bättre felmeddelanden
- [x] Confirmation dialogs innan radering
- [ ] Tooltips för alla ikoner
- [ ] Keyboard shortcuts (Ctrl+S för spara, etc.)

### Datakvalitet
- [x] Default värden för nya poster (datum, förfallodatum och moms)
- [ ] Validera OCR-nummer
- [ ] Validera organisationsnummer
- [x] Automatisk beräkning av förfallodatum
- [ ] Bokförda utlägg ska inte gå att ändra eller radera (knapparna är dolda, men API:et tillåter det)
- [ ] Ett utlägg vars verifikation är vänd ska inte gå att markera som utbetalt
- [ ] Kunna inaktivera konton i kontoplanen. Rapporterna måste rättas först: ett inaktivt konto med saldo försvinner i dag ur
  balansräkningen, resultaträkningen och huvudboken som PDF, och balansräkningen går då inte ihop

### Rapporter
- [ ] Årsöversikt på dashboard
- [x] Kundreskontra
- [x] Leverantörsreskontra
- [x] Huvudbok per konto (inkl. PDF-export)

### Export
- [ ] CSV-export för alla listor
- [ ] Fakturabilaga som ZIP
- [ ] Kvittosamling som PDF

---

## Teknisk skuld att adressera

1. **Tester**
   - [x] Enhetstester för services (grundläggande)
   - [x] Integrationstester för API (grundläggande)
   - [ ] E2E-tester för kritiska flöden

2. **Dokumentation**
   - [x] API-dokumentation (Swagger/OpenAPI)
   - [x] Utvecklardokumentation
   - [x] Användarmanual (wikin)

3. **Säkerhet**
   - Input sanitization
   - SQL injection prevention (redan ORM, men dubbelkolla)
   - XSS prevention
   - CSRF protection
   - [x] Rate limiting (i nginx)

4. **Error handling**
   - Bättre error boundaries i React
   - Retry logic för API-anrop
   - Graceful degradation

---

## Community & Open Source

### Om projektet ska bli open source:
- [x] Välj licens (BSD 3-Clause)
- [x] Contributing guidelines
- [ ] Code of conduct
- [ ] Issue templates
- [ ] PR templates
- [ ] Changelog

### Community building:
- [ ] Discord/Slack server
- [ ] Forum för support
- [x] Wiki för dokumentation
- [ ] Video tutorials

---

## Konkurrensanalys

### Jämför med:
- **Fortnox** - Marknadsledare i Sverige
- **Visma eEkonomi** - Stor aktör
- **Bokio** - Gratis alternativ
- **Billy** - Dansk, modern UI

### Reknirs konkurrensfördel:
- ✅ Open source (potential)
- ✅ Gratis self-hosted
- ✅ Fullständig kontroll över data
- ✅ Anpassningsbar
- ✅ Modern tech stack
- ✅ API-first design

### Vad som saknas jämfört med konkurrenter:
- ❌ Bankintegration
- ❌ E-faktura
- ❌ Mobil app
- ❌ Lön
- ❌ Skatteverket-integration
- ❌ Support & onboarding

---

**Senast uppdaterad:** 2027-01-01
**Version:** 1.4.0
**Status:** Funktionell MVP - lämplig för testning och utveckling, ej för produktionsdrift ännu
