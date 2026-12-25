# Script di Deploy e Verifica

Questa cartella contiene script bash per l'installazione, la verifica e l'aggiornamento del sito Studio Legale.

## 📋 Indice

| Script | Descrizione | Quando usarlo |
|--------|-------------|---------------|
| `1_install.sh` | Installazione iniziale | Primo deploy su nuovo server |
| `2_verifiche.sh` | Verifica produzione | Dopo ogni deploy, monitoraggio |
| `update_from_upstream.sh` | Aggiornamento da upstream | Sincronizzazione con repo originale |

> **💡 Nota importante:** I primi due script sono **posizione-indipendenti**:
> - `1_install.sh` installa nella directory `APP_DIR` configurata, **non** dove viene eseguito
> - `2_verifiche.sh` verifica il `DOMAIN` configurato via HTTP, può essere eseguito da **qualsiasi macchina**
>
> `update_from_upstream.sh` va invece lanciato dalla cartella del progetto: vedi [UPGRADE.md](../UPGRADE.md)

---

## 1️⃣ 1_install.sh - Installazione Iniziale

### Cosa fa

- Verifica prerequisiti (Python, PostgreSQL, Nginx, Git)
- Crea database PostgreSQL
- Clona repository Git nella directory `APP_DIR`
- Crea virtualenv e installa dipendenze
- Controlla che ci sia il file `.env`: se manca si ferma (vedi sotto)
- Esegue migrazioni Django e collectstatic
- Crea e abilita il servizio Gunicorn systemd `gunicorn_studio`, senza avviarlo
- Crea superuser admin
- Mostra un esempio di configurazione Nginx, da applicare a mano

### Configurazione

Modifica le variabili all'inizio dello script:

```bash
DOMAIN="example.com"              # Il tuo dominio
APP_DIR="/www/wwwroot/${DOMAIN}"  # Dove verrà installato il sito
REPO_URL="https://github.com/..."
DB_NAME="studio_db"
DB_USER="studio_user"
DB_PASS="CHANGE_THIS_PASSWORD"    # ⚠️ CAMBIA QUESTA PASSWORD!
```

### Esecuzione

```bash
# Sul server, come root, DA QUALSIASI CARTELLA
sudo bash /path/to/scripts/1_install.sh

# Oppure dalla home
sudo bash ~/1_install.sh

# ✅ Lo script installerà in APP_DIR, non nella directory corrente
```

**Il file `.env` va creato a mano.** Lo script cerca il modello `deploy/env.production.example`, che non è nel repository: alla prima esecuzione si ferma al passo 5. Dalla cartella `APP_DIR`:

```bash
cp .env.example .env
nano .env    # SECRET_KEY, ALLOWED_HOSTS, DATABASE_URL, pagamenti, email
```

Poi rilancia lo script: riprende da dove si era fermato.

**Prima di avviare il servizio**, in `/etc/systemd/system/gunicorn_studio.service` aggiungi questa riga nella sezione `[Service]`, altrimenti il sito parte con le impostazioni di sviluppo (DEBUG attivo):

```ini
Environment="DJANGO_SETTINGS_MODULE=sld_project.settings.production"
```

Il servizio usa utente e gruppo `www`, quelli di aaPanel: senza aaPanel cambiali, per esempio in `www-data`. Lo script lavora come root, quindi dai a quell'utente la cartella del sito, dove scrive socket, log e allegati:

```bash
sudo chown -R www:www /www/wwwroot/example.com   # la tua APP_DIR
sudo systemctl daemon-reload && sudo systemctl start gunicorn_studio
```

Nell'esempio Nginx mostrato dallo script aggiungi `client_max_body_size 25M;` nel blocco `server` del sito: senza, Nginx rifiuta gli allegati oltre 1 MB.

### Prerequisiti

- Ubuntu/Debian con aaPanel (opzionale)
- Python 3.11.5+ con `venv` e `pip`, PostgreSQL, Nginx, Git installati
- `libmagic1` (`apt install libmagic1`): lo script non lo controlla, ma senza il sito rifiuta gli allegati e `migrate` si ferma

---

## 2️⃣ 2_verifiche.sh - Verifica Produzione

### Cosa fa

Verifica il sito in produzione tramite richieste HTTP al dominio configurato.

**Non richiede accesso al server** - può essere eseguito da qualsiasi macchina con connessione internet.

### Cosa verifica

| # | Categoria | Dettagli |
|---|-----------|----------|
| 1 | **DNS** | Risoluzione, redirect HTTP→HTTPS, www→naked |
| 2 | **SSL/TLS** | Certificato valido, scadenza, TLS 1.2/1.3 |
| 3 | **Security Headers** | HSTS, X-Frame-Options, CSP, Referrer-Policy |
| 4 | **File Statici** | CSS, Logo, Favicon, Compressione gzip |
| 5 | **SEO** | Title, Meta description, Canonical, Open Graph |
| 6 | **Schema.org** | JSON-LD, LegalService, postalCode, address |
| 7 | **Risorse SEO** | robots.txt, sitemap.xml, domini corretti |
| 8 | **Pagine** | Status code di tutte le pagine dal menu |
| 9 | **Performance** | HTTP/2, Keep-Alive, TTFB |
| 10 | **Domini** | Confronto www vs naked domain |

### Configurazione

```bash
DOMAIN="example.com"  # Il dominio da verificare
```

### Esecuzione

```bash
# Da qualsiasi macchina (locale, server, CI/CD)
bash scripts/2_verifiche.sh

# Esempio: dal tuo Mac per verificare il sito in produzione
bash ~/Desktop/2_verifiche.sh

# ✅ Verifica il DOMAIN configurato via HTTP, non serve essere sul server
```

### Output

- ✓ Test passati (verde)
- ⚠ Warning da valutare (giallo)  
- ✗ Errori da risolvere (rosso)
- **Score finale** in percentuale

---

## 🔧 Dipendenze

| Comando | 1_install.sh | 2_verifiche.sh |
|---------|:------------:|:--------------:|
| bash    | ✓            | ✓              |
| nginx   | ✓            |                |
| pip3    | ✓            |                |
| curl    |              | ✓              |
| openssl |              | ✓              |
| dig     |              | ✓              |
| bc      |              | opzionale      |
| python3 | ✓            |                |
| git     | ✓            |                |
| psql    | ✓            |                |

---

## 📍 Riepilogo Posizioni

| Script | Dove eseguirlo | Cosa modifica/verifica |
|--------|----------------|------------------------|
| `1_install.sh` | Sul server (qualsiasi cartella) | Installa in `APP_DIR` configurato |
| `2_verifiche.sh` | Ovunque (anche il tuo laptop) | Verifica `DOMAIN` via HTTP |

---

## 🔄 Workflow tipico

```bash
# 1. Prima installazione (sul server): .env, servizio e Nginx come spiegato sopra
sudo bash scripts/1_install.sh

# 2. Verifica che tutto funzioni (da qualsiasi macchina)
bash scripts/2_verifiche.sh

# 3. Dopo ogni deploy, verifica di nuovo
bash scripts/2_verifiche.sh
```
