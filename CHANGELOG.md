# Changelog

Tutte le modifiche significative a questo progetto sono documentate in questo file.

Il formato è basato su [Keep a Changelog](https://keepachangelog.com/it/1.0.0/),
e questo progetto aderisce al [Semantic Versioning](https://semver.org/lang/it/).

## [2.1.0] - 2026-12-25

### ✨ Nuove Funzionalità
- Impostazioni Studio: prenotazioni e domiciliazioni possono arrivare a indirizzi diversi
- `1_install.sh` prepara il file `.env`, il dominio del sito e il servizio con le impostazioni di produzione, e si può rilanciare per aggiornare
- `2_verifiche.sh` riceve il dominio come argomento e controlla anche DEBUG, allegati e file riservati

### 🐛 Correzioni
- Prenotazioni: un impegno del calendario o un appuntamento fuori griglia toglie tutti gli orari che tocca, anche con slot diversi da 30 minuti
- Pagine 403 e 500: l'email è quella di Impostazioni Studio; quando scade un modulo compare la pagina in italiano
- L'email dello studio non è più in chiaro nei dati strutturati JSON-LD
- Durata e prezzo nei testi della pagina Contatti e dell'admin seguono la configurazione
- `setup_demo_data` conserva dominio e Impostazioni Studio e usa icone esistenti
- `2_verifiche.sh`: certificato e versioni TLS verificati davvero, titoli con apostrofo riconosciuti

## [2.0.0] - 2026-12-25

### 📦 Versioni
- Wagtail 6.4.1 → 8.1.1, Django 5.2.9 → 5.2.20, Pillow 11.1 → 13.0.0, Gunicorn 27.0.1, icalendar 7.3.3
- Dipendenze di produzione e di test in due file di lock con le impronte dei pacchetti

### ✨ Nuove Funzionalità
- Se il pagamento non parte la richiesta resta salvata come "Da ricontattare" e lo studio riceve un avviso
- Impostazioni Studio: colori con controllo della leggibilità, email che riceve gli avvisi, prezzo della consulenza
- Comando `test_paypal` per verificare le credenziali
- Ricerca in italiano: trova singolare e plurale

### ♿ Accessibilità (obiettivo WCAG 2.2 AA)
- Calendario, allegati e pannello Accessibilità si usano da tastiera
- Gli errori dei moduli stanno accanto ai campi, i dati scritti non si perdono
- I titoli delle pagine non saltano livelli

### 🔒 Security
- Gli allegati dei clienti stanno in `private_media/` e si scaricano solo dall'admin
- Azioni dell'admin protette da permessi, webhook Stripe con segreto obbligatorio, niente dati dei clienti nei log

### ⚠️ Breaking Changes
- Il prezzo si scrive in Impostazioni Studio: `BOOKING_PRICE_CENTS` del `.env` viene copiato una volta da `migrate`, poi non è più letto
- "Durata slot" e "Cache Google Calendar" non sono più nell'admin: valgono `BOOKING_SLOT_DURATION` e `GOOGLE_CALENDAR_CACHE_TTL` del `.env`
- Domiciliazioni: numero R.G. e data dell'udienza obbligatori per tutte le voci, tranne quella con codice `unep`
- Servono le nuove regole Nginx per gli allegati e gli indici da ricostruire: vedi `UPGRADE.md`

## [1.4.0] - 2026-01-04

### ✨ Nuove Funzionalità
- **Matomo Analytics - Integrazione completa**:
  - Ordine operazioni corretto: `setDoNotTrack` prima di `trackPageView`
  - Fallback `<noscript>` con tracking pixel per browser senza JavaScript
  - **CSP dinamico**: Content-Security-Policy legge dominio Matomo da database (SiteSettings) con cache
  - Nessuna dipendenza da variabili `.env` per Matomo (tutto configurabile da admin Wagtail)

- **Test E2E Matomo** (`tests/e2e/test_matomo_tracking.py`):
  - 8 test Playwright che simulano visitatori reali
  - Verifica caricamento `matomo.js` dopo consenso cookie
  - Intercettazione richieste/risposte a `matomo.php`
  - Test percorso visitatore multi-pagina
  - Verifica assenza errori JavaScript Matomo
  - Test connessione reale al server Matomo

- **Ottimizzazione Google Calendar**:
  - Cache TTL ridotta da 10 a 2 minuti per aggiornamenti più reattivi
  - Pre-sync calendario all'apertura pagina prenotazione (evita 60 chiamate separate)
  - Nuovo endpoint `/prenota/prefetch/` per mantenere cache calda in background
  - Prefetch automatico via `fetch()` al caricamento pagina

### 🔧 Fix
- **SEO Title pagine Django**: aggiunto `{% block title %}` a:
  - `/prenota/` → "Prenota una Consulenza"
  - `/privacy/` → "Privacy Policy"  
  - `/termini/` → "Condizioni Generali di Contratto"

### 🧪 Test
- **5 nuovi test TDD Matomo** (`sld_project/tests.py`):
  - `test_matomo_tracker_order_correct`: verifica ordine operazioni
  - `test_matomo_noscript_fallback_present`: verifica fallback noscript
- **8 test E2E Matomo** con Playwright:
  - Simulazione accettazione cookie
  - Verifica stato `window.matomoLoaded`
  - Intercettazione chiamate HTTP a Matomo
  - Test server Matomo raggiungibile

### ⚠️ Note Deploy
- La CSP ora legge il dominio Matomo da SiteSettings (database) automaticamente
- Non serve più `MATOMO_URL` in `.env` se configurato in admin Wagtail
- Il middleware CSP usa cache per evitare query DB ad ogni richiesta

---

## [1.3.0] - 2026-01-04

### ✨ Nuove Funzionalità
- **Script di installazione server** (`scripts/1_install.sh`):
  - Installazione automatizzata completa: PostgreSQL, Nginx, Gunicorn, Django/Wagtail
  - Configurazione systemd per servizio gunicorn
  - Setup SSL con Let's Encrypt
  - Variabili configurabili in cima allo script (DOMAIN, APP_DIR, DB_*, REPO_URL)
  - Position-independent: installa in APP_DIR, non nella directory corrente

- **Script di verifica produzione** (`scripts/2_verifiche.sh`):
  - 10 categorie di controlli HTTP: DNS, SSL, Security Headers, Static Files, SEO, Schema.org, robots/sitemap, Pages, Performance, Domain Comparison
  - Report colorato con percentuale successo per categoria
  - Position-independent: eseguibile da qualsiasi macchina con accesso internet

- **Documentazione scripts** (`scripts/README.md`):
  - Guida completa per entrambi gli script
  - Requisiti, configurazione, esempi d'uso
  - Workflow consigliati

### 📚 Documentazione
- **README.md aggiornato**:
  - Nuova sezione "Deploy e Verifica" con link agli script
  - Istruzioni parallele Docker/Senza Docker per:
    - Quick Start
    - pip-audit (sicurezza dipendenze)
    - Test di sicurezza
    - Test unitari
    - Deploy manuale

### 🔧 Fix
- **Schema.org postalCode**: aggiunto campo CAP in SiteSettings per LocalBusiness
- **Dominio sitemap/robots.txt**: usa dominio configurato invece di request.host

---

## [1.2.0] - 2026-01-03

### ✨ Nuove Funzionalità
- **Modalità pagamento flessibile**: `STRIPE_MODE` e `PAYPAL_MODE` supportano ora il valore `off`
  - Se un provider è `off`, il pulsante corrispondente viene nascosto
  - Se entrambi sono `off`, il pagamento è differito via email (pulsante mostra "Richiedi appuntamento" senza prezzo)
- **Reinvio email da Wagtail admin**: nuova bulk action "📧 Reinvia email" per gli appuntamenti
  - Sostituisce l'azione Django admin con una più accessibile in Wagtail
  - Supporto selezione multipla con pagina di conferma
- **Admin AvailabilityRule**: colonna "Stato" con badge colorati (verde attiva, grigio disabilitata)
- **Admin Allineamento Calendario**: nuova pagina per verificare sincronizzazione Google Calendar/appuntamenti
- **Cancellazione sicura appuntamenti orfani**: rimozione con conferma degli appuntamenti non più in Google Calendar
- **Admin slot_count**: campo modificabile per gestire durata appuntamento

### ♿ Accessibilità
- **Widget accessibilità posizionamento dinamico**:
  - Rileva automaticamente cookie banner e Wagtail userbar
  - Si sposta sopra gli elementi fissi quando presenti
  - CSS responsive per mobile/tablet/desktop
  - Pulsanti dimensionati per viewport (più piccoli su mobile)
- **Reset completo (pulsante R)**: resetta sia preferenze accessibilità che cookie consent
- **Pannello adattivo**: larghezza full-width su mobile, 320px su desktop

### 🔧 Refactoring Configurazione Pagamenti
- **PaymentConfig**: nuova classe centralizzata per gestione modalità pagamento
- **Context processor**: `payment_config_context` per accesso facile nei template
- **Rimossi campi duplicati da SiteSettings**: `payment_mode`, `stripe_public_key`, `paypal_client_id`
- **Tutte le chiavi pagamento ora solo in `.env`**: nessuna ridondanza tra database e file config
- **Aggiornato `.env.example`** con tutte le variabili necessarie
- **Migrato PayPal da SDK deprecata a API REST v2**: rimosso `paypalrestsdk`, usa `requests` direttamente

### 🐛 Bug Fix
- **Rate limiting nei test**: `RateLimitMixin` ora rispetta `RATELIMIT_ENABLE` setting
- **Payment link 500 error**: aggiunto import `Decimal` mancante in views.py
- **Payment link redirect**: ora fa redirect HTTP invece di JSON response
- **Token nascosto nei form**: aggiunto campo hidden per POST su tutte le form

### ⚠️ Breaking Changes
- Dopo `migrate`, le configurazioni pagamento vanno inserite in `.env`:
  ```bash
  PAYMENT_MODE=sandbox
  STRIPE_MODE=sandbox   # sandbox | live | off
  STRIPE_PUBLIC_KEY=pk_test_xxx
  STRIPE_SECRET_KEY=sk_test_xxx
  PAYPAL_MODE=sandbox   # sandbox | live | off
  PAYPAL_CLIENT_ID=xxx
  PAYPAL_CLIENT_SECRET=xxx
  ```
- **PayPal**: rimossa dipendenza `paypalrestsdk` (deprecata), ora usa API REST v2

### 📄 Licenza
- Progetto ora rilasciato sotto **CC-BY 4.0** (Creative Commons Attribution 4.0)

### 🧪 Test
- **29 nuovi test TDD** per PaymentConfig e ResendEmailBulkAction
- **Riorganizzazione struttura test**: unificata in `tests/unit/` e `tests/e2e/`
- **Nuovi test contact** (`tests/unit/contact/test_models.py`):
  - Validazione email standard e PEC
  - Gestione email unicode/IDN
  - Test modelli ContactPage, SocialLink, ContactFormField
- **Nuovi test SiteSettings** (`tests/unit/sld_project/test_settings.py`):
  - Validazione coordinate lat/lng (range, precisione, formato italiano)
  - Test campi obbligatori e singleton
- **180 test E2E** tutti passanti (accessibilità, cookie banner, interazioni complete)
- **~115 test unitari** organizzati per modulo

---

## [1.1.0] - 2026-01-03

### 🔒 Security
- **Django 5.2.9**: aggiornamento critico per CVE-2025-13372 (SQL Injection) e CVE-2025-64460 (DoS)
- **requests 2.32.4**: fix CVE-2024-47081 (leak credenziali .netrc)
- **pip 25.3**: fix CVE-2025-8869
- **pip-audit**: scansione CVE ora integrata nel workflow

### 🛡️ Security Hardening
- **28 test di sicurezza**: copertura completa di tutte le patch implementate
- **HTTP Security Headers**: HSTS, CSP, X-Frame-Options, X-Content-Type-Options in produzione
- **SECRET_KEY**: obbligatoriamente caricata da .env
- **ALLOWED_HOSTS**: configurabile da .env
- **Rate Limiting**: protezione form con django-ratelimit (10/min contatti, 5/min booking)
- **File Validation**: MIME type checking con python-magic
- **WAGTAILDOCS_SERVE_METHOD**: 'serve_view' per protezione documenti

### 🔄 Modifiche
- **Logo/Favicon**: migrati da Document a Image (supporto SVG nativo)
- **Template URL**: `.file.url` per Wagtail Image invece di `.url`

### 📦 Dipendenze Aggiornate
| Pacchetto | Versione Precedente | Nuova Versione |
|-----------|---------------------|----------------|
| Django    | 5.2.1               | 5.2.9          |
| requests  | 2.32.3              | 2.32.4         |

### ⚠️ Breaking Changes
- Logo e Favicon devono essere ricaricati come **Immagini** (non più Documenti)
- Dopo `migrate`, azzerare manualmente i campi se esistono dati:
  ```sql
  UPDATE sld_project_sitesettings SET logo_id = NULL, favicon_id = NULL;
  ```

---

## [1.0.1] - 2026-01-02

### 🐛 Bugfix
- **Navbar z-index**: corretto posizionamento navbar sopra mappa Leaflet (z-index 9998)
- **Email Footer protetta**: codifica Base64 anti-spam anche nel footer
- **Coordinate**: accettano virgola come separatore decimale (auto-conversione)

### 🔄 Modifiche
- **twitter_handle → x_url**: rinominato campo, ora URLField (URL completo profilo X)
- **Privacy/Terms in DB**: contenuto pagine legali ora editabile da SiteSettings
- **Icona X nel footer**: aggiornata da Twitter a X con logo ufficiale

### ✨ Nuovi Campi SiteSettings
- `favicon`: icona sito configurabile da admin
- `privacy_policy`: contenuto Privacy Policy (HTML con variabili)
- `terms_conditions`: contenuto Condizioni Generali (HTML con variabili)

### 📝 Variabili Pagine Legali
Supportate: `{{studio_name}}`, `{{lawyer_name}}`, `{{address}}`, `{{city}}`, `{{email}}`, `{{email_pec}}`, `{{phone}}`

---

## [1.0.0] - 2026-01-02

### ✨ Features
- **Sistema Prenotazioni**: calendario interattivo, slot 30 min, pagamento Stripe/PayPal
- **Domiciliazioni Legali**: form completo con upload documenti, notifiche email
- **8 Aree di Attività**: Penale, Famiglia, Civile, Lavoro, Amministrativo, Consumatori, Recupero Crediti, Mediazione
- **Videochiamate Jitsi**: link generati automaticamente per consulenze video
- **SiteSettings Centralizzato**: tutti i dati studio configurabili da admin Wagtail
- **Email Conferma**: con allegato iCal (.ics) per aggiunta a calendario
- **Cookie Banner GDPR**: conforme con gestione consensi
- **Analytics**: supporto Google Analytics 4 e Matomo
- **Festività Italiane**: comando `setup_holidays` per bloccare date automaticamente
- **Protezione Email**: codifica Base64 anti-scraping

### 🔧 Comandi
- `setup_demo_data`: crea dati demo completi (pagine, servizi, appuntamenti, domiciliazioni)
- `setup_holidays`: genera festività italiane come date bloccate

### 📦 Stack
- Django 5.2 + Wagtail 6.4
- PostgreSQL 15
- TailwindCSS (CDN)
- Docker + Docker Compose

### 📝 Documentazione
- README.md con Quick Start
- CUSTOMIZATION_GUIDE.md per personalizzazione
- 93 test automatici

---

## Versioning

- `MAJOR.MINOR.PATCH` (es: 1.2.3)
- **MAJOR**: breaking changes, richiede migrazione manuale
- **MINOR**: nuove feature, retrocompatibili
- **PATCH**: bugfix, aggiornamento sicuro
