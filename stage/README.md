# STAGE locale

Copia locale del sito con Apple `container` 1.0: `sld-db` (PostgreSQL 16) e `sld-web` (gunicorn).

```bash
stage/stage.sh reset-db   # ricrea DB e media dal backup, anonimizzati
stage/stage.sh up         # avvia o ricrea sld-web: http://localhost:8010
stage/stage.sh logs -f    # log, comprese le email (stampate, mai inviate)
stage/stage.sh down       # elimina sld-web; sld-db resta acceso
stage/stage.sh test       # tutti i test veloci su Linux e PostgreSQL (o solo i percorsi indicati)
container exec sld-web python manage.py update_index   # un comando di manage.py: qui reindicizza la ricerca
```

- **Codice modificato**: rilanciare `up` (pochi secondi). Il repo è montato in sola lettura.
- **`requirements.txt`, `requirements-test.txt` o `Dockerfile` modificati**: rilanciare `up` o `test`. Il sito usa un'immagine con le sole dipendenze di produzione, i test una con `requirements-test.txt`. Ogni tag è calcolato su quei file, quindi l'immagine si ricostruisce da sola e tornando indietro si riusa quella vecchia.
- **Migrazioni**: `up` le applica al DB `sld_stage`, che è l'unico usato dallo STAGE.
- **Ripartire puliti**, per esempio dopo aver provato una versione più nuova: `reset-db` e poi `up`.
- **Segreti**: `stage/.env.stage`, generato al primo avvio e ignorato da git. Contiene anche utente e password dell'admin di prova.

`stage/settings.py` parte da `production.py`, toglie l'obbligo di HTTPS e spegne email, pagamenti reali, Google Calendar e statistiche. Sono valori fissi: un `.env` nel repo non li cambia.

Se `sld-db` non esiste, `up` lo crea con la password in `stage-db.pw` nella cartella di backup (`SLD_BACKUP_DIR`, predefinita `~/Coding/SLD-backup-2026-12-24`).

## Dati

`reset-db` legge `db.dump` e `media.tgz` dalla cartella di backup, senza modificarla, e applica `anonymize.sql`:

- elimina sessioni, invii dei form, prenotazioni, domiciliazioni, eventi del calendario e registri dell'admin;
- rende anonimi gli utenti e toglie loro l'accesso; aggiunge l'admin di prova;
- svuota SMTP, Matomo e Analytics in Impostazioni Studio e sostituisce i destinatari delle email;
- sposta il sito Wagtail su `localhost:8010`.

Se resta un'email di utenti o clienti in una qualsiasi colonna, lo script si ferma, scarta la copia e lascia `sld_stage` com'era. Dai media estrae solo immagini e documenti pubblici, mai gli allegati dei clienti. Quelli caricati durante le prove vanno in `stage/data/private_media`, che `reset-db` svuota.
