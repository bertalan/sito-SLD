# Studio Legale – SLD

[![Version](https://img.shields.io/badge/version-2.0.0-blue.svg)](CHANGELOG.md)
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC%20BY%204.0-lightgrey.svg)](https://creativecommons.org/licenses/by/4.0/)
[![Security](https://img.shields.io/badge/security-pip--audit-green.svg)](requirements.txt)

Sito web professionale per Studio Legale, realizzato con Wagtail/Django, Docker (o senza) e frontend brutalista. Progettato per soddisfare esigenze di prenotazione, domiciliazioni, contatti, pagamenti online e presentazione delle aree di attività.

📚 **Documentazione**: [CUSTOMIZATION_GUIDE.md](CUSTOMIZATION_GUIDE.md) | [UPGRADE.md](UPGRADE.md) | [CHANGELOG.md](CHANGELOG.md)

---

## ⚡ Quick Start - Prima Installazione

### 🐳 Con Docker (consigliato per sviluppo)

```bash
# 1. Clona e configura
git clone https://github.com/bertalan/sito-SLD.git
cd sito-SLD
cp .env.example .env

# 2. Avvia Docker
docker compose up --build -d

# 3. Migrazioni e dati demo
docker compose exec web python manage.py migrate
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py setup_demo_data

# 4. Accedi
# Sito: http://localhost:8000
# Admin: http://localhost:8000/admin/
```

### 🐍 Senza Docker (consigliato per produzione)

```bash
# 1. Clona e configura
git clone https://github.com/bertalan/sito-SLD.git
cd sito-SLD
cp .env.example .env

# 2. Crea virtualenv e installa dipendenze
python3 -m venv venv
source venv/bin/activate  # Linux/macOS
# oppure: venv\Scripts\activate  # Windows
pip install -r requirements.txt
# Per gli allegati serve anche libmagic: apt install libmagic1 (macOS: brew install libmagic)

# 3. Configura database PostgreSQL
# Crea database e utente, poi modifica .env con le credenziali

# 4. Migrazioni e dati demo
python manage.py migrate
python manage.py createsuperuser
python manage.py setup_demo_data

# 5. Avvia server di sviluppo
python manage.py runserver

# 6. Accedi
# Sito: http://localhost:8000
# Admin: http://localhost:8000/admin/
```

> 💡 **Per deploy in produzione** senza Docker, usa lo script [`scripts/1_install.sh`](scripts/1_install.sh): prepara database, codice e servizio Gunicorn e mostra un esempio di configurazione Nginx. Leggi prima [scripts/README.md](scripts/README.md).

---

### 📦 Cosa crea `setup_demo_data`
- ✅ **SiteSettings** con dati studio configurabili
- ✅ **HomePage** con testi hero
- ✅ **8 Aree di attività** (Penale, Famiglia, Civile, Lavoro, Amministrativo, Consumatori, Recupero Crediti, Mediazione)
- ✅ **Pagina Contatti** con recapiti e mappa
- ✅ **Pagina Domiciliazioni** per colleghi avvocati
- ✅ **Pagina Articoli** con indice e 8 articoli demo (guide legali, novità normative, sentenze)
- ✅ **3 Categorie articoli** (Guide Legali, Novità Normative, Sentenze e Commenti)
- ✅ **Regole disponibilità** (Lun-Ven 9-13, 15-18)
- ✅ **2 Appuntamenti demo** (date relative: sempre nel futuro prossimo)
- ✅ **2 Domiciliazioni demo** (date relative: sempre attuali)

### 📅 Festività Italiane (opzionale)

```bash
# Con Docker:
docker compose exec web python manage.py setup_holidays  # default per 2 anni
docker compose exec web python manage.py setup_holidays --years 5

# Senza Docker:
python manage.py setup_holidays # default per 2 anni
python manage.py setup_holidays --years 5

# Lista festività disponibili
docker compose exec web python manage.py setup_holidays --list
```

👉 **Personalizza i dati** da: Admin → Impostazioni → Impostazioni Studio

---

## Funzionalità principali

### 🗓️ Sistema di Prenotazione
- Calendario interattivo a slot: durata in `BOOKING_SLOT_DURATION` (30 minuti se manca), più slot consecutivi fino a `BOOKING_MAX_SLOTS`
- Navigazione mensile avanti/indietro
- Regole di disponibilità configurabili per giorno della settimana
- Blocco date specifiche (festività, ferie)
- Scelta modalità: **in presenza** o **videochiamata**
- Pagamento al momento della prenotazione; il prezzo si scrive in Impostazioni Studio
- Se il pagamento non parte, la richiesta resta salvata come "Da ricontattare" e lo studio riceve un avviso
- Integrazione **Stripe** (carte di credito) e **PayPal** (API REST v2)
- **Modalità pagamento flessibile**: ogni provider può essere `sandbox`, `live` o `off`
- **Pagamento differito**: se entrambi i provider sono `off`, il pulsante diventa "Richiedi appuntamento" e la richiesta arriva come "Da ricontattare"
- Upload allegati (PDF, DOC, immagini - max 20MB in tutto)

### 📹 Videochiamate Jitsi
- Generazione automatica link Jitsi per consulenze video
- Codice anonimizzato (nessun dato personale nel link)
- Link incluso in email di conferma

### 📧 Email e Notifiche
- Email conferma cliente con allegato **iCal** (.ics)
- Email notifica studio con dettagli appuntamento
- Testo semplice; la conferma di rimborso anche in HTML
- Link alla mappa della sede, se indicato in Impostazioni Studio
- **Reinvio email da Wagtail**: bulk action "📧 Reinvia email" per reinviare conferme

### 📋 Domiciliazioni Legali
- Form con dati dell'avvocato, ufficio giudiziario, causa e attività richieste
- Campi: numero RG, Tribunale, data udienza, giudice
- Upload documenti multipli
- Notifica email automatica allo studio e conferma all'avvocato

### 📍 Contatti
- Indirizzo, telefoni, email e PEC presi da Impostazioni Studio
- Mappa interattiva **OpenStreetMap** con Leaflet.js, se ci sono le coordinate
- Nessun form: la pagina mostra solo i recapiti

### ⚖️ Aree di Attività
- Aree tematiche con pagine dedicate (8 nei dati demo)
- Icone **Lucide** per ogni area
- Testi modificabili dall'admin
- Ordinamento personalizzabile

### 📄 Pagine Legali
- Condizioni Generali di Contratto (`/termini/`)
- Privacy Policy GDPR (`/privacy/`)

### 🍪 Cookie Banner GDPR
- Banner conforme al GDPR con 3 opzioni: Accetta, Rifiuta, Personalizza
- Gestione consenso cookie tecnici e analitici
- Preferenze salvate per 7 giorni
- Link alla Privacy Policy integrato

### ♿ Widget Accessibilità
- **Controlli disponibili**:
  - Dimensione testo (80%-200%)
  - Modalità contrasto: Normale, Alto, Invertito
  - Evidenzia link
  - Focus potenziato
  - Blocca animazioni
  - Modalità lettura
  - Cursore grande
- **Posizionamento dinamico**:
  - Si sposta automaticamente sopra il cookie banner
  - Responsive per mobile/tablet/desktop
  - Non interferisce con la Wagtail userbar
- **Pulsante Reset (R)**: resetta tutte le preferenze (accessibilità + cookie)
- Preferenze salvate in localStorage

### 📊 Analytics (GA4 + Matomo)
- Supporto **Google Analytics 4** (GA4)
- Supporto **Matomo** (alternativa privacy-friendly)
- Possibilità di usare uno, entrambi o nessuno
- Caricamento condizionale basato sul consenso cookie
- Funzione `trackEvent()` unificata per entrambe le piattaforme
- **CSP dinamico**: Content-Security-Policy legge dominio Matomo da database (se lo cambi, riavvia il servizio)
- **Fallback noscript**: tracking pixel per browser senza JavaScript
- **Test E2E Matomo** con Playwright

### 🔒 Protezione Anti-Scraping Email
- Email codificate in **Base64** nell'HTML sorgente
- Decodifica solo su interazione utente (hover/click)
- Bot vedono solo placeholder testuali
- Protezione nel footer e nella pagina Contatti; l'indirizzo resta leggibile nei dati strutturati JSON-LD e in alcune pagine di prenotazioni e domiciliazioni

### 🗺️ SEO & Indicizzazione
- **Sitemap XML** dinamica (`/sitemap.xml`) via Wagtail
- **robots.txt** dinamico (`/robots.txt`)
- Meta tag Open Graph e Twitter Card
- Canonical URL automatici

### 🎨 Design
- Stile **brutalista** moderno
- Palette: nero, bianco, grigio, magenta; si cambia solo da **Impostazioni Studio → Colori**
- Logo caricato dall'admin (SVG, PNG o JPG)
- Layout responsive mobile-first
- Font: tracking-tight, uppercase headings

### 🔧 Amministrazione
- Backend **Wagtail CMS** completo
- Menu admin raggruppati per sezione
- Gestione disponibilità e date bloccate
- File `.ics` di un appuntamento, dalla pagina Verifica allineamento
- **Badge stato regole**: colori verde/grigio per regole attive/disabilitate
- **Allineamento calendario**: verifica sincronizzazione Google Calendar
- **Cancellazione appuntamenti orfani**: rimozione sicura con conferma
- **Slot count modificabile**: gestione durata appuntamento in admin

## Stack Tecnologico

| Componente | Tecnologia |
|------------|------------|
| CMS | Wagtail 8.1.1 |
| Backend | Django 5.2.20 |
| Linguaggio | Python 3.12 (minimo 3.11.5) |
| Database | PostgreSQL 16 (15 nel Docker Compose) |
| Frontend | Tailwind CSS (CDN) |
| Icone | Lucide |
| Mappe | Leaflet.js + OpenStreetMap |
| Pagamenti | Stripe, PayPal (API REST v2) |
| Videochiamate | Jitsi Meet |
| Container | Docker + Docker Compose |
| Server WSGI | Gunicorn 27.0.1 |
| Immagini | Pillow 13.0.0 |
| File statici | Nginx |

## 🔒 Sicurezza

### Vulnerabilità CVE
Il progetto viene regolarmente scansionato con `pip-audit`:

```bash
# pip-audit non è fra le dipendenze: pip install pip-audit
# Controllo sul file di lock della produzione:
pip-audit -r requirements.txt --no-deps

# Atteso al 25/12/2026: una sola segnalazione, CVE-2026-137940 di Pillow,
# per cui non esiste ancora una versione corretta
```

### Misure implementate
- ✅ **HTTP Security Headers**: HSTS, CSP, X-Frame-Options, X-Content-Type-Options
- ✅ **Rate Limiting**: protezione form con django-ratelimit
- ✅ **File Validation**: MIME type checking con python-magic
- ✅ **Secret Management**: SECRET_KEY e API keys in .env (mai in codice)
- ✅ **WAGTAILDOCS_SERVE_METHOD**: 'serve_view' per protezione documenti

### Test di sicurezza
```bash
# Con Docker:
docker compose exec web python -m pytest sld_project/security_tests/ -v

# Senza Docker (con venv attivo):
python -m pytest sld_project/security_tests/ -v
```

## Test e TDD

Il progetto segue il metodo TDD (Test Driven Development):

- **Pytest + pytest-django**: tutti i moduli hanno test automatici
- **Test veloci** e **controlli di accessibilità nel browser** su modelli, viste, pagine, pagamenti, email, iCal, SEO, GDPR, sicurezza, Matomo
- **Struttura test unificata**:
  ```
  tests/
  ├── unit/           # Test unitari Django
  │   ├── booking/    # Modelli, viste, pagamenti, email
  │   ├── contact/    # Pagina contatti
  │   ├── domiciliazioni/ # Modulo ed email
  │   ├── home/       # SEO tags, JSON-LD
  │   ├── panel/      # Pannello admin
  │   ├── search/     # Ricerca in italiano
  │   └── sld_project/ # SiteSettings, configurazione, sicurezza
  ├── a11y/           # Controlli di accessibilità con axe-core (browser)
  └── e2e/            # Test end-to-end Playwright (vedi tests/e2e/README.md)
  ```

### Dipendenze
I file `requirements.txt` (produzione) e `requirements-test.txt` (produzione più strumenti di test) sono generati con le impronte dei pacchetti: non vanno modificati a mano. Le versioni si scelgono in `requirements.in` e `requirements-test.in`; i comandi per rigenerarli sono in testa a `requirements.in`.

### Esecuzione test:
```sh
# Strumenti di test (con Docker: build con --build-arg REQUIREMENTS=requirements-test.txt)
pip install -r requirements-test.txt

# Tutti i test veloci - Con Docker:
docker compose exec web python -m pytest

# Tutti i test veloci - Senza Docker (con venv attivo):
python -m pytest

# Test E2E (sito acceso e Playwright installato)
cd tests/e2e && pytest -v -n 4

# Accessibilità con axe-core (Chromium di Playwright o Chrome, serve la rete)
python -m pytest tests/a11y -n 2
```

### Copertura test:
- ✅ Modelli Appointment, AvailabilityRule, BlockedDate
- ✅ API slot disponibili
- ✅ Pagamenti Stripe/PayPal
- ✅ Generazione iCal (presenza + video)
- ✅ Invio email conferma
- ✅ Videochiamate Jitsi
- ✅ Gestione slot duplicati
- ✅ Servizi e aree di attività
- ✅ Sitemap XML e robots.txt
- ✅ Cookie banner GDPR (E2E su 6 viewport)
- ✅ Widget accessibilità (E2E su 6 viewport)
- ✅ Google Analytics 4 e Matomo
- ✅ Consenso privacy nei form
- ✅ Validazione email e PEC
- ✅ Validazione coordinate geografiche lat/lng
- ✅ PaymentConfig e ResendEmailBulkAction
- ✅ Sicurezza (headers, rate limit, file validation, secrets)

## Configurazione

### Variabili d'ambiente (.env) - Configurazione server e pagamenti

```env
# Django
SECRET_KEY=your-secret-key
ALLOWED_HOSTS=localhost,127.0.0.1

# Database
DATABASE_URL=postgres://user:pass@host:5432/dbname

# Pagamenti (demo | sandbox | live)
PAYMENT_MODE=sandbox

# Stripe (sandbox | live | off)
STRIPE_MODE=off
STRIPE_PUBLIC_KEY=pk_test_xxx
STRIPE_SECRET_KEY=sk_test_xxx
STRIPE_WEBHOOK_SECRET=whsec_xxx

# PayPal (sandbox | live | off)
PAYPAL_MODE=sandbox
PAYPAL_CLIENT_ID=xxx
PAYPAL_CLIENT_SECRET=xxx

# Google Calendar (opzionale)
GOOGLE_CALENDAR_ICAL_URL=https://calendar.google.com/calendar/ical/xxx/basic.ics
```

### SiteSettings (Admin Wagtail) - Dati studio e contenuti

Vai su: **Admin → Impostazioni → Impostazioni Studio**

| Sezione | Configurazioni |
|---------|----------------|
| Identità Studio | Nome studio, avvocato, logo, icona, immagine per i social |
| 🎨 Colori | Colori del sito, con controllo della leggibilità |
| 📧 Email | Email e PEC visibili ai clienti, email che riceve gli avvisi, email separate per prenotazioni e domiciliazioni |
| 📞 Contatti | Telefono, cellulare |
| 📍 Sede | Indirizzo, città, provincia, CAP, link e coordinate della mappa |
| 🌐 Web & Social | Sito, Facebook, X, LinkedIn |
| 📋 Domiciliazioni | Tribunali e uffici, tipi di udienza |
| 💳 Prenotazioni | Prezzo consulenza |
| 📊 Analytics | Google Analytics 4, Matomo |
| 📹 Videochiamate | Prefisso stanze Jitsi |
| 📄 Pagine Legali | Privacy Policy, Termini e Condizioni |

> ℹ️ Vanno **solo in `.env`**: chiavi di Stripe e PayPal, casella che spedisce le email (`EMAIL_*`), indirizzo e cache di Google Calendar, durata degli appuntamenti (`BOOKING_SLOT_DURATION`).


## Struttura progetto

```
sito-SLD/
├── articles/          # Articoli e approfondimenti
├── booking/           # Prenotazioni, pagamenti, email, iCal
├── contact/           # Pagina contatti, mappa
├── domiciliazioni/    # Form domiciliazioni legali
├── home/              # Homepage, modelli Wagtail
├── scripts/           # Installazione, verifica e aggiornamento
├── search/            # Ricerca in italiano
├── services/          # Aree di attività
├── sld_project/       # Settings Django, templates base, URL
│   ├── settings/
│   ├── templates/
│   └── static/
├── tests/             # Test suite unificata
│   ├── unit/          # Test unitari per modulo
│   │   ├── booking/
│   │   ├── contact/
│   │   ├── domiciliazioni/
│   │   ├── home/
│   │   ├── panel/
│   │   ├── search/
│   │   └── sld_project/
│   ├── a11y/          # Accessibilità nel browser
│   └── e2e/           # Test E2E Playwright
├── stage/             # Copia locale di prova con Apple container
├── docker-compose.yml
├── Dockerfile
├── gunicorn.conf.py
├── nginx.conf                 # Esempio di configurazione Nginx
├── requirements.in            # Versioni scelte (produzione)
├── requirements.txt           # Lock di produzione, generato
├── requirements-test.in       # Strumenti di test
├── requirements-test.txt      # Lock per i test, generato
└── manage.py
```

## Deploy Produzione

### 🚀 Script di Deploy e Verifica

La cartella `scripts/` contiene strumenti per il deploy e il monitoraggio:

| Script | Uso | Dove eseguirlo |
|--------|-----|----------------|
| [`1_install.sh`](scripts/1_install.sh) | Primo setup su server | Sul server (qualsiasi cartella) |
| [`2_verifiche.sh`](scripts/2_verifiche.sh) | Verifica salute sito | Ovunque (anche in locale) |

```bash
# 1. Primo deploy (sul server, come root, da qualsiasi cartella)
#    Lo script installa in APP_DIR configurato, non nella directory corrente
sudo bash scripts/1_install.sh

# 2. Verifica produzione (da qualsiasi macchina con accesso internet)
#    Verifica il DOMAIN configurato via HTTP
bash scripts/2_verifiche.sh
```

> 📖 Vedi [scripts/README.md](scripts/README.md) per documentazione dettagliata.

### Deploy manuale con Docker

`docker-compose.yml` è pensato per lo sviluppo: usa `runserver` e un database con password fissa. Per provare Gunicorn con le impostazioni di produzione, che accettano solo HTTPS e quindi vogliono un proxy davanti:

```sh
# Collect static
docker compose exec web python manage.py collectstatic --noinput

# Gunicorn al posto di runserver, sulla porta 8000
docker compose stop web
docker compose run --rm --service-ports \
  -e DJANGO_SETTINGS_MODULE=sld_project.settings.production -e USE_TCP_SOCKET=1 \
  web gunicorn sld_project.wsgi:application -c gunicorn.conf.py
```

### Deploy manuale senza Docker

Il progetto include:
- `gunicorn.conf.py` per la produzione: il percorso del socket in `bind` è un esempio, da cambiare
- file statici serviti da Nginx dalla cartella `static/`
- Supporto proxy Nginx (X-Forwarded headers)

```sh
# Con virtualenv attivo
source venv/bin/activate

# Senza questa variabile il sito parte con le impostazioni di sviluppo (DEBUG attivo).
# Va impostata nel servizio: scritta nel .env non ha effetto
export DJANGO_SETTINGS_MODULE=sld_project.settings.production

# Collect static
python manage.py collectstatic --noinput

# Run with gunicorn
gunicorn sld_project.wsgi:application -c gunicorn.conf.py
```

> 💡 **Consigliato**: Usa [`scripts/1_install.sh`](scripts/1_install.sh) per preparare il server con Gunicorn come servizio systemd. Nginx va configurato a mano, partendo dall'esempio che lo script mostra alla fine.

### Licenze

#### Codice sorgente
Il codice di questo progetto è rilasciato come template riutilizzabile per studi legali.

#### Dipendenze open source

| Pacchetto | Licenza |
|-----------|---------|
| Django | BSD-3-Clause |
| Wagtail | BSD-3-Clause |
| PostgreSQL | PostgreSQL License |
| Tailwind CSS | MIT |
| Lucide Icons | ISC |
| Leaflet.js | BSD-2-Clause |
| OpenStreetMap | ODbL |
| Jitsi Meet | Apache-2.0 |
| Stripe SDK | MIT |
| Gunicorn | MIT |
| WhiteNoise | MIT |
| Pillow | MIT-CMU |
| pytest | MIT |

#### Font e risorse
- Logo: si carica dall'admin in Impostazioni Studio

---

## 📄 Licenza

Questo progetto è rilasciato sotto licenza [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).

Sei libero di:
- **Condividere** — copiare e ridistribuire il materiale in qualsiasi mezzo o formato
- **Adattare** — remixare, trasformare e costruire sul materiale per qualsiasi scopo, anche commerciale

A condizione di dare **attribuzione** appropriata, fornire un link alla licenza e indicare se sono state apportate modifiche.

---

📄 **Per la personalizzazione avanzata**, consulta [CUSTOMIZATION_GUIDE.md](CUSTOMIZATION_GUIDE.md)

Sviluppato con ❤️ e giudizio