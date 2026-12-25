# Guida Aggiornamento da Template

Questa guida spiega come mantenere la tua installazione di produzione aggiornata con le nuove versioni del template.

## 🏗️ Architettura Consigliata

```
┌─────────────────────────────────┐
│   bertalan/sito-SLD (template)  │  ← Repository pubblico
│   upstream                      │
└──────────────┬──────────────────┘
               │
               ▼
┌─────────────────────────────────┐
│   tuo-repo/sito-sld-prod        │  ← Tuo repository privato
│   origin                        │
└─────────────────────────────────┘
```

## 📋 Setup Iniziale (una volta sola)

### Opzione A: Partendo dal template

```bash
# 1. Clona il template
git clone https://github.com/bertalan/sito-SLD.git mio-studio-legale
cd mio-studio-legale

# 2. Rinomina origin in upstream
git remote rename origin upstream

# 3. Aggiungi il tuo repository come origin
git remote add origin git@github.com:tuo-username/mio-studio-legale.git

# 4. Push iniziale
git push -u origin main
```

### Opzione B: Hai già un repository

```bash
cd mio-studio-legale

# Aggiungi il template come upstream
git remote add upstream https://github.com/bertalan/sito-SLD.git

# Verifica
git remote -v
# origin    git@github.com:tuo-username/mio-studio-legale.git (fetch)
# upstream  https://github.com/bertalan/sito-SLD.git (fetch)
```

## 🔄 Aggiornamento da Template

### Metodo Automatico (consigliato)

```bash
./scripts/update_from_upstream.sh
```

### Metodo Manuale

```bash
# 1. Fetch aggiornamenti
git fetch upstream

# 2. Vedi cosa c'è di nuovo
git log --oneline main..upstream/main

# 3. Leggi il CHANGELOG
curl -s https://raw.githubusercontent.com/bertalan/sito-SLD/main/CHANGELOG.md | head -50

# 4. Merge nel tuo branch
git checkout main
git merge upstream/main

# 5. Risolvi eventuali conflitti
# I conflitti tipici sono in file che hai personalizzato

# 6. Commit e push
git push origin main
```

## ⚠️ Gestione Conflitti

### File che NON dovresti modificare (core)
Questi file vengono aggiornati dal template. Evita modifiche dirette:
- `booking/*.py`
- `domiciliazioni/*.py`
- `home/management/commands/*.py`
- `sld_project/settings/*.py`
- Migrazioni (`*/migrations/*.py`)

### File che PUOI personalizzare
Questi sono tuoi, il template non li sovrascrive:
- `.env` (mai committato)
- `media/*` e `private_media/*` (mai committati)
- Testi, colori, logo e dati dello studio: stanno nel database, si cambiano dall'admin

### File ibridi (attenzione ai conflitti)
- Template HTML (`sld_project/templates/` e `*/templates/`) - struttura dal template, modifiche tue
- `README.md` - potresti voler mantenere il tuo

### Risoluzione tipica

```bash
# Se hai conflitto su un file core, prendi la versione upstream
git checkout --theirs path/to/file.py

# Se hai conflitto su un file tuo, mantieni la tua versione
git checkout --ours path/to/my-custom-file.html

# Dopo aver risolto
git add .
git commit -m "Merge upstream vX.Y.Z"
```

## 🗄️ Migrazioni Database

Dopo ogni aggiornamento:

```bash
# Sviluppo (Docker)
docker compose exec web python manage.py migrate

# Produzione (senza Docker). Con le impostazioni di produzione `migrate` si ferma
# se nel .env mancano la posta o la modalità di pagamento
source venv/bin/activate
export DJANGO_SETTINGS_MODULE=sld_project.settings.production
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
sudo systemctl restart gunicorn_studio   # il nome del tuo servizio
```

Se il sito è stato installato con `scripts/1_install.sh` della versione 2.1.0 o successiva, basta rilanciare lo script: fa gli stessi passi. Con la versione di prima lo script si ferma senza cambiare niente e l'aggiornamento si fa a mano. In quel caso controlla che in `/etc/systemd/system/gunicorn_studio.service` ci sia `Environment="DJANGO_SETTINGS_MODULE=sld_project.settings.production"`: lo script di allora non la scriveva e il sito girava in modalità di sviluppo.

### Tornare da Wagtail 8.1 a 6.4

Dopo le migrazioni di Wagtail 8.1 il codice vecchio non riesce più a caricare immagini, ad aprire l'admin con un utente nuovo e ad aggiornare la ricerca. Prima di rimetterlo, con il codice **nuovo** ancora installato:

```bash
python manage.py migrate wagtailusers 0014
python manage.py migrate wagtailsearch 0008
python manage.py migrate wagtailcore 0094
python manage.py migrate wagtailadmin 0005
```

I contenuti restano: si perdono solo la preferenza sulle scorciatoie da tastiera e i permessi dati ai gruppi sui singoli siti.

### Se le migrazioni falliscono

1. **Migrazione già applicata a mano**: segnala come eseguita, sempre con il suo numero
   ```bash
   # Vedi quali mancano
   python manage.py showmigrations <app>
   # Marca come applicate, senza eseguirle, tutte quelle fino al numero indicato
   python manage.py migrate <app> <numero> --fake
   ```
   Senza numero `--fake` segna anche quelle nuove, e le colonne che dovevano creare non ci saranno. Per le prime migrazioni di `booking`, riunite in `0001_initial_squashed`, non serve: Django le riconosce da solo.

2. **Tabella già esiste**: tabelle della prima migrazione già presenti nel database
   ```bash
   python manage.py migrate <app> --fake-initial
   ```

## 📦 Aggiornamento Dipendenze

Se `requirements.txt` è cambiato:

```bash
# Docker
docker compose build --no-cache
docker compose up -d

# Produzione
pip install -r requirements.txt --upgrade
```

Se è cambiata la versione di Wagtail, dopo `migrate` e `collectstatic` ricostruisci gli indici (pochi secondi, il sito resta acceso):

```bash
python manage.py update_index               # ricerca nel sito
python manage.py rebuild_references_index   # "usato in" di immagini e documenti
```

## 💳 Accesso a PayPal

Dopo ogni aggiornamento, e ogni volta che cambi le credenziali, verifica che PayPal accetti il sito:

```bash
python manage.py test_paypal; echo "codice: $?"
```

Chiede solo l'accesso, nella modalità scritta in `PAYPAL_MODE`: non crea ordini, non muove denaro e non mostra le credenziali. Il codice è 0 se sono accettate, 1 se sono rifiutate, se PayPal non risponde o se non c'è nulla da verificare (PayPal spento, sito in demo). Finché l'accesso non è accettato i clienti non possono pagare e le loro richieste restano "Da ricontattare".

Se il servizio legge il `.env` con `EnvironmentFile` di systemd, prova con lo stesso ambiente: systemd tiene come parte del valore anche un commento scritto sulla stessa riga, mentre `manage.py` da solo lo toglie e la verifica riuscirebbe lo stesso.

```bash
sudo systemd-run --wait --pipe -p EnvironmentFile=/percorso/del/progetto/.env -p User=UTENTE \
  -p WorkingDirectory=/percorso/del/progetto /percorso/del/progetto/venv/bin/python manage.py test_paypal
```

## 🔒 Nginx: allegati dei clienti

Gli allegati di prenotazioni e domiciliazioni stanno in `private_media/` (o in `PRIVATE_MEDIA_ROOT`, se impostata nel `.env`) e si scaricano solo dall'admin. Quelli caricati in passato restano in `media/`, quindi vanno bloccati anche lì.

Nel blocco `server` del sito aggiungi queste righe, accanto a `location /media/`:

```nginx
location ^~ /media/appointments/ { return 404; }
location ^~ /media/domiciliazioni/ { return 404; }
location ^~ /private_media/ { return 404; }
```

`^~` serve: senza, una regola con espressione regolare (per esempio `location ~ \.(jpg|png)$`, che alcuni pannelli aggiungono da soli) avrebbe la precedenza e servirebbe comunque i file.

Nello stesso blocco controlla che `location /static/` punti a `static/`: `staticfiles/`, indicata in passato da `1_install.sh`, non esiste.

Porta anche `client_max_body_size` a `25M`: gli allegati possono arrivare a 20 MB, a cui si aggiungono gli altri dati del modulo.

**L'ordine conta.** Se il `root` del vhost è la cartella del progetto, prima delle regole nginx servirebbe anche i file di `private_media/`.

```bash
# 1. Regole nginx, poi controllo e ricarica
sudo nginx -t && sudo nginx -s reload

# 2. Dalla cartella del progetto. UTENTE e GRUPPO sono quelli del servizio Gunicorn:
#    systemctl show -p User -p Group <servizio>
sudo install -d -o UTENTE -g GRUPPO -m 700 private_media

# 3. Solo se esistono allegati già collegati a prenotazioni o domiciliazioni: vanno
#    spostati con lo stesso percorso, altrimenti l'admin risponde 404
#    media/appointments/12/file.pdf -> private_media/appointments/12/file.pdf

# 4. Aggiornamento del codice, migrate, riavvio

# 5. Con il percorso di un file che esiste davvero in media/appointments/: deve rispondere 404
curl -sI https://tuo-dominio.it/media/appointments/<cartella>/<file> | head -1
```

## 🔖 Versioning

Il template segue [Semantic Versioning](https://semver.org/):

| Versione | Significato | Azione |
|----------|-------------|--------|
| `1.0.x` → `1.0.y` | Bugfix | Aggiorna tranquillamente |
| `1.x.0` → `1.y.0` | Nuove feature | Leggi CHANGELOG, poi aggiorna |
| `x.0.0` → `y.0.0` | Breaking changes | Leggi UPGRADE notes, backup, test |

## 🛡️ Backup Prima di Aggiornare

```bash
# Database
pg_dump -U postgres dbname > backup_$(date +%Y%m%d).sql

# Media e allegati dei clienti
sudo tar -czvf media_$(date +%Y%m%d).tar.gz media/ private_media/

# Codice
git stash  # se hai modifiche non committate
```

## 📞 Supporto

- **Issues**: https://github.com/bertalan/sito-SLD/issues
- **Changelog**: [CHANGELOG.md](CHANGELOG.md)
- **Guida personalizzazione**: [CUSTOMIZATION_GUIDE.md](CUSTOMIZATION_GUIDE.md)
