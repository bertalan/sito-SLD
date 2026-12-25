# Guida Personalizzazione Sito Studio Legale

## Stack
- Django 5.2.20 + Wagtail 8.1.1 + TailwindCSS, Python 3.12
- Docker: `docker compose up -d`
- Test: `docker compose exec web python -m pytest` (vedi README, sezione Test)

## ⚠️ Importante: Configurazione Centralizzata

**I dati dello studio e i contenuti sono in SiteSettings (database).** Si modificano da: Admin → Impostazioni → Impostazioni Studio

**Chiavi, password e configurazione del server sono nel `.env`**: pagamenti, casella che spedisce le email, Google Calendar, durata degli appuntamenti. L'elenco è in `.env.example`.

## Architettura Dati Centralizzata

**SiteSettings** (`sld_project/models.py`) = unica fonte per i dati dello studio:

### 📋 Identità Studio
```python
studio_name, lawyer_name, logo, favicon, default_social_image
```

> **logo**: immagine SVG/PNG/JPG caricata in Wagtail **Immagini** (non Documenti)
> **favicon**: immagine PNG/SVG per l'icona del browser (i file ICO non si possono caricare)
> **default_social_image**: immagine 1200x630 per le condivisioni social

### 📧 Email
```python
email        # Email visibile ai clienti: sito, firma delle email, inviti di calendario, risposte dei clienti
email_pec    # PEC visibile ai clienti: sito e firma delle email
alert_email  # Email che riceve gli avvisi del sito: obbligatoria, i clienti non la vedono

# Facoltative, per affidare gli avvisi a persone o caselle diverse
bookings_email        # prenotazioni, richieste da ricontattare, pagamenti da verificare
domiciliazioni_email  # richieste di domiciliazione
```

> Se una delle due facoltative è vuota, i suoi avvisi arrivano ad `alert_email`. Se manca anche quella non
> partono e nei log c'è un errore. L'email visibile ai clienti non riceve mai avvisi.
> La casella che **spedisce** è un'altra cosa: si configura nel `.env` (`EMAIL_*` e `DEFAULT_FROM_EMAIL`).

### 📞 Contatti
```python
phone, mobile_phone
```

### 📍 Sede
```python
address, city, province, cap, maps_lat, maps_lng, maps_url
```

> **maps_lat/maps_lng**: coordinate come testo, accettano sia punto che virgola (es: `41,9028` → salvato come `41.9028`)

### 🌐 Web & Social
```python
website, facebook_url, x_url, linkedin_url
```

### 📹 Videochiamate
```python
jitsi_room_prefix
```

### 💳 Pagamenti (v1.2.0+)

> ⚠️ **Breaking Change v1.2.0**: Le chiavi pagamento sono state **rimosse da SiteSettings** e vanno configurate **solo in `.env`**.

**In SiteSettings** (Admin → Impostazioni → Impostazioni Studio):
```python
booking_price_cents    # Prezzo della durata minima in centesimi (es: 6000 = €60), almeno 1000
```

**In `.env`**:
```bash
# Modalità globale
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
```

**Modalità flessibile**:
- Una modalità che manca vale `off`; una scritta male ferma `manage.py check` e `migrate`
- Se `STRIPE_MODE=off`: pulsante Stripe nascosto
- Se `PAYPAL_MODE=off`: pulsante PayPal nascosto
- Se **entrambi** `off`: il checkout non contatta nessun fornitore e tiene la richiesta come lead, stato "Da ricontattare"

**PaymentConfig** (`booking/payment_config.py`):
```python
from booking.payment_config import PaymentConfig

config = PaymentConfig()
config.stripe_enabled     # True se STRIPE_MODE != 'off'
config.paypal_enabled     # True se PAYPAL_MODE != 'off'
config.payment_deferred   # True se entrambi disabilitati
config.stripe_mode        # 'sandbox', 'live', 'off'
config.paypal_mode        # 'sandbox', 'live', 'off'
```

**Context processor** (già configurato in settings):
```django
{# Nei template #}
{% if payment_config.stripe_enabled %}
  <button>Paga con Stripe</button>
{% endif %}
{% if payment_config.payment_deferred %}
  <button>Richiedi appuntamento</button>
{% endif %}
```

### 📜 Pagine Legali
```python
privacy_policy, terms_conditions
```

> Contenuto HTML per Privacy e Condizioni Generali. Supporta variabili:
> `{{studio_name}}`, `{{lawyer_name}}`, `{{address}}`, `{{city}}`, `{{email}}`, `{{email_pec}}`, `{{phone}}`

### 📊 Analytics
```python
ga4_measurement_id      # Google Analytics 4
matomo_url, matomo_site_id  # Matomo
```

### 📅 Google Calendar
Si configura nel `.env`, perché l'indirizzo contiene un codice segreto:
```bash
GOOGLE_CALENDAR_ICAL_URL=https://calendar.google.com/calendar/ical/xxx/basic.ics
GOOGLE_CALENDAR_CACHE_TTL=120  # secondi
```

**Accesso nei template:**
```django
{{ settings.sld_project.SiteSettings.studio_name }}
{{ settings.sld_project.SiteSettings.email|b64encode }}  {# anti-spam #}
```

**Accesso in Python:**
```python
from sld_project.models import SiteSettings
settings = SiteSettings.get_current()
# oppure
settings.get_contact_dict()  # ritorna dict con i dati visibili ai clienti
```

## Dati dello studio in email e calendario

`sld_project/mail.py`, usato da `booking` e `domiciliazioni`:
- `get_studio()`: dati da mostrare ai clienti. Un campo vuoto resta vuoto e chi lo usa lo omette
- `signature(studio)`: firma delle email
- `studio_inbox(campo)`: destinatario degli avvisi allo studio (il campo indicato oppure `alert_email`)

## Template Filter b64encode

`home/templatetags/seo_tags.py` - per offuscare email:
```python
@register.filter
def b64encode(value):
    if not value:
        return ''
    return base64.b64encode(str(value).encode('utf-8')).decode('utf-8')
```

## Pagine Wagtail

| Pagina | Model | Slug |
|--------|-------|------|
| Home | `home.HomePage` | `home` |
| Servizi | `services.ServicesIndexPage` | `aree-attivita` |
| Contatti | `contact.ContactPage` | `contatti` |
| Domiciliazioni | `domiciliazioni.DomiciliazioniPage` | `domiciliazioni` |
| Articoli | `articles.ArticleIndexPage` | `articoli` |

## Domiciliazioni - Tribunali

Impostazioni Studio → Domiciliazioni, un ufficio per riga nel formato `codice|Nome`. Il nome
compare nel modulo, nelle email e come luogo negli inviti di calendario.

## Demo Data

```bash
docker compose exec web python manage.py setup_demo_data
```

Se una HomePage esiste già il comando si ferma. Con `--force` prosegue e crea solo ciò che manca: i contenuti esistenti restano.
Crea:
- SiteSettings con dati studio
- HomePage con testi hero
- 8 ServiceAreas (aree di attività)
- ServicesIndexPage, ContactPage, DomiciliazioniPage
- **ArticleIndexPage** con 8 articoli demo
- **3 Categorie articoli** (Guide Legali, Novità Normative, Sentenze e Commenti)
- AvailabilityRules (Lun-Ven 9-13, 15-18)
- **2 Appuntamenti demo** (date relative: domani e dopodomani lavorativi)
- **2 Domiciliazioni demo** (date relative: +3 e +5 giorni lavorativi)

### 📰 Articoli Demo

| Titolo | Categoria | Aree Collegate |
|--------|-----------|----------------|
| Guida in stato di ebbrezza | Guide Legali | Diritto Penale |
| Separazione consensuale | Guide Legali | Famiglia e Successioni |
| Ritardo consegna auto | Novità Normative | Consumatori, Civile |
| Licenziamento per giusta causa | Sentenze | Diritto Lavoro |
| Ricorso al TAR | Guide Legali | Amministrativo |
| Decreto ingiuntivo non pagato | Guide Legali | Recupero Crediti, Civile |
| Mediazione obbligatoria | Guide Legali | Mediazione |
| Eredità con debiti | Novità Normative | Famiglia e Successioni |

> Gli articoli hanno contenuti HTML completi (circa 200 parole) e date di pubblicazione scaglionate.

## Festività Italiane

Comando dedicato per bloccare le festività nel calendario prenotazioni:

```bash
# Festività per i prossimi 2 anni (default)
docker compose exec web python manage.py setup_holidays

# Per 5 anni
docker compose exec web python manage.py setup_holidays --years 5

# Escludi alcune festività
docker compose exec web python manage.py setup_holidays --exclude pasquetta ferragosto

# Solo alcune festività
docker compose exec web python manage.py setup_holidays --include-only natale pasqua

# Rimuovi e ricrea
docker compose exec web python manage.py setup_holidays --clear --years 3

# Lista festività disponibili
docker compose exec web python manage.py setup_holidays --list
```

Festività supportate: `capodanno`, `epifania`, `pasqua`, `pasquetta`, `liberazione`, `lavoro`, `repubblica`, `ferragosto`, `ognissanti`, `immacolata`, `natale`, `stefano`

> Pasqua e Pasquetta sono calcolate automaticamente (date mobili).

## Migrazioni

Ogni app ha le sue, in `*/migrations/`
```bash
docker compose exec web python manage.py migrate
docker compose exec web python manage.py makemigrations <app>
```

## File Chiave per Personalizzazione

| Cosa | File |
|------|------|
| Logo | SiteSettings → `logo` (immagine caricata dall'admin; se manca non viene mostrato) |
| Footer | `sld_project/templates/includes/footer.html` |
| Nav | `sld_project/templates/includes/navigation.html` |
| Hero | `home/templates/home/home_page.html` |
| SEO | `home/templatetags/seo_tags.py` |
| Privacy/Terms | SiteSettings → `privacy_policy`, `terms_conditions` (contenuto da DB) |
| Colori | SiteSettings → pannello Colori. Nei template solo le classi `brand-*`: `brand-black`, `brand-white`, `brand-gray`, `brand-silver`, `brand-accent`, `brand-dark`, `brand-accent-hover`; su sfondo scuro `brand-gray-on-dark` e `brand-accent-on-dark`, per i testi attenuati `brand-gray-muted` |

## Icone

Lucide Icons via CDN. Usa i nomi del catalogo [lucide.dev/icons](https://lucide.dev/icons), per esempio `scale`, `users`, `briefcase`, `landmark`, `coins`, `handshake`: con un nome che non esiste l'icona non compare

## Funzionalità Admin (v1.2.0+)

### 📧 Reinvio Email Appuntamenti
Da Admin → Prenotazioni → Appuntamenti:
1. Seleziona uno o più appuntamenti
2. Dal menu azioni, scegli **"📧 Reinvia email"**
3. Conferma nella pagina di riepilogo

### 🔄 Allineamento Google Calendar
Verifica sincronizzazione tra appuntamenti e Google Calendar:
- Admin → Prenotazioni → **Verifica allineamento**
- Mostra appuntamenti orfani: quelli senza un evento alla stessa ora in Calendar, perché cancellato o non ancora aggiunto
- Cancellazione sicura con conferma

### 📊 Badge Stato Regole Disponibilità
Le regole mostrano badge colorati:
- 🟢 **Verde**: regola attiva
- ⚪ **Grigio**: regola disabilitata

### ⏱️ Slot Count Modificabile
Campo `slot_count` ("Numero slot") editabile per gestire durata appuntamento, in multipli di `BOOKING_SLOT_DURATION` (30 minuti se manca nel `.env`).

## Comandi Utili

```bash
# Shell Django
docker compose exec web python manage.py shell

# Collectstatic
docker compose exec web python manage.py collectstatic --noinput

# Superuser
docker compose exec web python manage.py createsuperuser
```

## Configurazione Produzione con Gunicorn

Per garantire che Django usi le impostazioni di produzione (DEBUG=False, sicurezza attiva), configura il servizio systemd. Nome e percorsi sono esempi. Con `scripts/1_install.sh` è già pronto e si chiama `gunicorn_studio.service`.

### File: `/etc/systemd/system/gunicorn-studiolegale.service`

```ini
[Unit]
Description=Gunicorn daemon for Studio Legale
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/var/www/studiolegale
Environment="DJANGO_SETTINGS_MODULE=sld_project.settings.production"
ExecStart=/var/www/studiolegale/venv/bin/gunicorn \
    --workers 3 \
    --bind unix:/var/www/studiolegale/sld.sock \
    sld_project.wsgi:application

[Install]
WantedBy=multi-user.target
```

### Applicare le modifiche

```bash
# Ricarica la configurazione systemd
sudo systemctl daemon-reload

# Riavvia il servizio
sudo systemctl restart gunicorn-studiolegale.service

# Verifica lo stato
sudo systemctl status gunicorn-studiolegale.service
```

### ⚠️ Importante

La variabile `DJANGO_SETTINGS_MODULE=sld_project.settings.production` è **essenziale** per:
- `DEBUG=False`
- Header di sicurezza HTTP attivi
- Redirect a HTTPS e cookie di sessione e CSRF inviati solo su HTTPS

Va scritta nel servizio: nel `.env` non ha effetto.

## Pagine di Errore Personalizzate

Il sito include pagine di errore personalizzate per 403, 404 e 500:

| Codice | Template | Descrizione |
|--------|----------|-------------|
| 403 | `sld_project/templates/403.html` | Accesso negato, anche quando scade la sessione di un modulo (errore CSRF) |
| 404 | `sld_project/templates/404.html` | Pagina non trovata |
| 500 | `sld_project/templates/500.html` | Errore del server |

Le pagine 403 e 500 includono un link mailto con informazioni diagnostiche automatiche (URL, timestamp, browser, ecc.) per facilitare la segnalazione degli errori. L'indirizzo è l'email visibile ai clienti di Impostazioni Studio: se manca, il link non compare.

## Note Importanti

1. **Mai hardcodare** dati studio nei template - usare SiteSettings
2. **mobile_phone** è opzionale, mostrare solo se compilato
3. **Email** sempre con `|b64encode` per anti-spam
4. I test devono passare: vedi README, sezione Test
5. Admin: `/admin/` (Wagtail) e `/django-admin/` (Django)
6. **In `.env`**: SECRET_KEY, ALLOWED_HOSTS, DATABASE_URL, EMAIL_* + **tutte le chiavi pagamento** (STRIPE_*, PAYPAL_*). In `.env.example` è scritto dove trovarle
7. Ogni campo SiteSettings ha `help_text` con istruzioni (es: dove trovare l'ID di Google Analytics)
8. **Produzione**: Assicurarsi che `DJANGO_SETTINGS_MODULE=sld_project.settings.production` sia configurato nel servizio Gunicorn
