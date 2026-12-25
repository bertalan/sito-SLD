# Script di Deploy e Verifica

Questa cartella contiene script bash per l'installazione, la verifica e l'aggiornamento del sito Studio Legale.

## 📋 Indice

| Script | Descrizione | Quando usarlo |
|--------|-------------|---------------|
| `1_install.sh` | Installazione iniziale | Primo deploy su nuovo server |
| `2_verifiche.sh` | Verifica produzione | Dopo ogni deploy, monitoraggio |
| `update_from_upstream.sh` | Aggiornamento da upstream | Sincronizzazione con repo originale |

> **💡 Dove si lanciano:**
> - `1_install.sh` sul server, da una copia fuori dalla cartella del sito
> - `2_verifiche.sh` da **qualsiasi macchina**, anche il tuo computer: guarda il sito come un visitatore
> - `update_from_upstream.sh` dalla cartella del progetto: vedi [UPGRADE.md](../UPGRADE.md)

---

## 1️⃣ 1_install.sh - Installazione Iniziale

### Prerequisiti

- Ubuntu o Debian, con o senza aaPanel, e un dominio che punta al server
- Python 3.11.5 o successivo con `venv`, PostgreSQL, Nginx, Git, curl, `libmagic1`: se manca qualcosa lo script si ferma e scrive il comando per installarlo
- I dati della casella di posta da cui il sito scrive

### Esecuzione

Copia lo script sul server e scrivi i tuoi valori nelle prime righe:

```bash
DOMAIN="example.com"              # Il tuo dominio, senza www
APP_DIR="/www/wwwroot/${DOMAIN}"  # Dove verrà installato il sito
REPO_URL="https://github.com/..."
DB_NAME="studio_db"
DB_USER="studio_user"
DB_PASS='CHANGE_THIS_PASSWORD'    # Una password nuova: la usa solo il sito
```

Poi, come root:

```bash
sudo bash 1_install.sh
```

**La prima volta si ferma a metà**, dopo aver creato il file `.env` con chiave segreta, dominio e database. Completa la posta e, se le hai già, le credenziali di pagamento, poi rilancia lo script: riprende da lì. Finché PayPal e Stripe sono spenti le richieste arrivano come "Da ricontattare".

### Cosa fa

1. Crea database e utente PostgreSQL
2. Scarica il codice in `APP_DIR`, che può contenere già i file di aaPanel
3. Crea l'ambiente Python e installa le dipendenze
4. Prepara il file `.env`
5. Esegue `migrate` e `collectstatic` con le impostazioni di produzione e scrive il dominio nel sito
6. Chiede nome e password dell'amministratore
7. Crea e avvia il servizio `gunicorn_studio` e controlla che risponda
8. Mostra i passi che restano a mano: Nginx, certificato, pagine di esempio

Il codice resta di root. Il sito gira come `www` con aaPanel, altrimenti come `www-data`, e scrive solo in `media/`, `private_media/`, `static/` e `logs/`.

### Rilanciarlo

Si può rilanciare quando si vuole: scarica il codice nuovo, applica le migrazioni e riavvia il servizio. Non cambia `.env`, amministratori e servizio già presenti. Se sul server ci sono modifiche che il nuovo codice sovrascriverebbe, si ferma senza toccarle.

Si ferma subito, senza cambiare niente, anche se il servizio `gunicorn_studio` è stato creato dalla versione 2.0.0 o precedente: quel sito si aggiorna a mano, come spiegato in [UPGRADE.md](../UPGRADE.md).

---

## 2️⃣ 2_verifiche.sh - Verifica Produzione

Legge il sito dall'esterno, una richiesta alla volta, senza modificare nulla.

```bash
bash scripts/2_verifiche.sh tuo-dominio.it
```

### Cosa verifica

| # | Categoria | Dettagli |
|---|-----------|----------|
| 1 | **Connettività** | Certificato valido per il dominio e per `www`, homepage, tempo di risposta, HTTP/2, redirect |
| 2 | **SSL/TLS** | TLS 1.2 e 1.3, scadenza del certificato |
| 3 | **Security Headers** | HSTS, X-Frame-Options, CSP, Referrer-Policy, versione del server nascosta |
| 4 | **File statici** | Compressione, `/static/`, cache, logo, favicon |
| 5 | **SEO** | Title, meta description, robots, canonical, Open Graph |
| 6 | **Schema.org** | Dati dello studio nel JSON-LD |
| 7 | **Robots e sitemap** | `robots.txt`, `sitemap.xml`, domini corretti |
| 8 | **Pagine** | Risposta delle pagine collegate dalla homepage |
| 9 | **Produzione** | DEBUG spento, allegati dei clienti, `.env` e `.git` non raggiungibili |

### Output

- ✓ Test passati (verde)
- ⚠ Warning da valutare (giallo)  
- ✗ Errori da risolvere (rosso)
- **Score finale** in percentuale

Esce con codice 1 se ci sono errori, 0 altrimenti: si può usare in un controllo automatico.
