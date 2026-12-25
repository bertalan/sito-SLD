#!/bin/bash
# STAGE locale con Apple `container`. Uso: stage/stage.sh reset-db|up|down|logs|test
# Con STAGE_PAYMENT_MODE=live il pagamento non parte e la richiesta diventa un lead.
set -euo pipefail

STAGE_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(dirname "$STAGE_DIR")"
BACKUP_DIR="${SLD_BACKUP_DIR:-$HOME/Coding/SLD-backup-2026-12-24}"
ENV_FILE="$STAGE_DIR/.env.stage"
MEDIA_DIR="$STAGE_DIR/data/media"
PRIVATE_DIR="$STAGE_DIR/data/private_media"
NET=sld-net
DB=sld-db
WEB=sld-web
URL=http://127.0.0.1:8010

errore() { echo "ERRORE: $*" >&2; exit 1; }

# Stampa un campo di `container inspect`, vuoto se il container non esiste
campo() {
  { container inspect "$1" 2>/dev/null || true; } | python3 -c '
import json, sys
try:
    stato = json.load(sys.stdin)[0]["status"]
except ValueError:
    sys.exit()
print(stato["state"] if sys.argv[1] == "stato" else stato["networks"][0]["ipv4Address"].split("/")[0])
' "$2"
}

# SQL come amministratore, via socket interno al container (nessuna password)
psql_admin() {
  container exec -i -e PGOPTIONS='-c client_min_messages=warning' "$DB" \
    psql -U postgres -X -q -v ON_ERROR_STOP=1 "$@"
}

prepara_env() {
  if [ ! -f "$ENV_FILE" ]; then
    (umask 077; python3 -c '
import secrets
print("# Generato da stage.sh: solo per lo STAGE, fuori da git")
print("SECRET_KEY=" + secrets.token_hex(32))
print("STAGE_DB_PASSWORD=" + secrets.token_hex(24))
print("STAGE_ADMIN_USER=stage-admin")
print("STAGE_ADMIN_PASSWORD=" + secrets.token_urlsafe(18))
' > "$ENV_FILE")
  fi
  grep -q '^STAGE_TEST_DB_PASSWORD=' "$ENV_FILE" ||
    echo "STAGE_TEST_DB_PASSWORD=$(python3 -c 'import secrets; print(secrets.token_hex(24))')" >> "$ENV_FILE"
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
}

prepara_db() {
  container system status >/dev/null 2>&1 || container system start
  case "$(campo "$DB" stato)" in
    running) ;;
    "")
      [ -f "$BACKUP_DIR/stage-db.pw" ] || errore "manca $BACKUP_DIR/stage-db.pw"
      container network inspect "$NET" >/dev/null 2>&1 || container network create "$NET"
      POSTGRES_PASSWORD="$(cat "$BACKUP_DIR/stage-db.pw")" container run --progress none -d --name "$DB" \
        --network "$NET" -m 1G -p 127.0.0.1:55433:5432 -e POSTGRES_PASSWORD \
        docker.io/library/postgres:16 >/dev/null ;;
    *) container start "$DB" >/dev/null ;;
  esac
  for _ in $(seq 30); do
    # -h: durante l'inizializzazione postgres risponde solo sul socket
    container exec "$DB" pg_isready -q -h 127.0.0.1 && break
    sleep 1
  done
  psql_admin <<SQL
SELECT 'CREATE ROLE sld_stage LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sld_stage') \gexec
ALTER ROLE sld_stage PASSWORD '$STAGE_DB_PASSWORD';
SELECT 'CREATE ROLE sld_test LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'sld_test') \gexec
ALTER ROLE sld_test NOSUPERUSER CREATEDB PASSWORD '$STAGE_TEST_DB_PASSWORD';
ALTER ROLE sld_test SET synchronous_commit = off;
SQL
}

# L'immagine contiene solo le dipendenze (il codice è montato), quindi il tag
# dipende da Dockerfile e file di lock: se cambiano, si ricostruisce da sola.
# Il sito usa requirements.txt come il LIVE, i test requirements-test.txt.
prepara_immagine() {
  local requisiti=$1 builder contesto
  IMMAGINE="$WEB:$(cat "$REPO_DIR/Dockerfile" "$REPO_DIR/$requisiti" | shasum -a 256 | cut -c1-12)"
  container image inspect "$IMMAGINE" >/dev/null 2>&1 && return
  echo "Costruisco $IMMAGINE"
  builder="$(campo buildkit stato)"
  contesto="$(mktemp -d)"
  cp "$REPO_DIR/$requisiti" "$contesto/"
  container build --progress plain --build-arg "REQUIREMENTS=$requisiti" -t "$IMMAGINE" \
    -f "$REPO_DIR/Dockerfile" "$contesto"
  rm -rf "$contesto"
  # Il builder occupa 2 GB: lo si lascia acceso solo se lo era già
  [ "$builder" = running ] || container builder stop >/dev/null
}

down() {
  [ -z "$(campo "$WEB" stato)" ] || container rm -f "$WEB" >/dev/null
}

up() {
  prepara_env
  prepara_db
  prepara_immagine requirements.txt
  if [ -z "$(psql_admin -At -c "SELECT 1 FROM pg_database WHERE datname = 'sld_stage'")" ]; then
    echo "DB sld_stage assente: lo creo vuoto (per i dati: stage/stage.sh reset-db)"
    psql_admin -c "CREATE DATABASE sld_stage OWNER sld_stage"
  fi
  mkdir -p "$MEDIA_DIR" "$PRIVATE_DIR"
  down
  # Su sld-net i nomi dei container non si risolvono: serve l'IP di sld-db,
  # che può cambiare a ogni riavvio. Le righe in /etc/hosts sono una seconda
  # barriera, oltre a stage/settings.py, verso i servizi LIVE.
  STAGE_DB_HOST="$(campo "$DB" ip)" container run --progress none -d --name "$WEB" --network "$NET" -m 1G \
    -p 127.0.0.1:8010:8000 \
    --mount "type=bind,source=$REPO_DIR,target=/app,readonly" \
    --mount "type=bind,source=$MEDIA_DIR,target=/media" \
    --mount "type=bind,source=$PRIVATE_DIR,target=/private_media" \
    -e SECRET_KEY -e STAGE_DB_PASSWORD -e STAGE_DB_HOST \
    -e STAGE_PAYMENT_MODE="${STAGE_PAYMENT_MODE:-demo}" \
    -e DJANGO_SETTINGS_MODULE=stage.settings -e USE_TCP_SOCKET=1 \
    "$IMMAGINE" sh -c '
      for h in api.stripe.com api-m.paypal.com api.paypal.com www.paypal.com api-m.sandbox.paypal.com calendar.google.com; do
        echo "127.0.0.1 $h" >> /etc/hosts
      done
      python manage.py migrate --noinput &&
      python manage.py collectstatic --noinput -v 0 &&
      exec gunicorn -c gunicorn.conf.py --workers 2 sld_project.wsgi:application' >/dev/null
  for _ in $(seq 60); do
    if curl -sf -o /dev/null "$URL/robots.txt"; then
      echo "STAGE attivo: http://localhost:8010 (admin: /admin/)"
      return
    fi
    [ "$(campo "$WEB" stato)" = running ] || break
    sleep 1
  done
  container logs "$WEB" | tail -40 >&2
  errore "$WEB non risponde"
}

# Il ripristino avviene in un DB provvisorio, che prende il nome sld_stage solo
# ad anonimizzazione riuscita: i dati reali non sono mai visibili al sito.
reset_db() {
  local tmp=sld_stage_tmp admin_hash
  [ -f "$BACKUP_DIR/db.dump" ] || errore "manca $BACKUP_DIR/db.dump"
  [ -f "$BACKUP_DIR/media.tgz" ] || errore "manca $BACKUP_DIR/media.tgz"
  prepara_env
  prepara_db
  down
  trap 'psql_admin -c "DROP DATABASE IF EXISTS sld_stage_tmp WITH (FORCE)"' EXIT
  psql_admin -c "DROP DATABASE IF EXISTS $tmp WITH (FORCE)" -c "CREATE DATABASE $tmp OWNER sld_stage"
  container exec -i "$DB" pg_restore -U postgres --role=sld_stage --no-owner --no-privileges \
    --exit-on-error -d "$tmp" < "$BACKUP_DIR/db.dump"
  # Formato di Django: pbkdf2_sha256$iterazioni$sale$hash
  admin_hash="$(python3 -c '
import base64, hashlib, os, secrets
sale, giri = secrets.token_hex(11), 1000000
h = hashlib.pbkdf2_hmac("sha256", os.environ["STAGE_ADMIN_PASSWORD"].encode(), sale.encode(), giri)
print(f"pbkdf2_sha256${giri}${sale}${base64.b64encode(h).decode()}")
')"
  { printf "\\set admin_user '%s'\n\\set admin_hash '%s'\n" "$STAGE_ADMIN_USER" "$admin_hash"
    cat "$STAGE_DIR/anonymize.sql"
  } | psql_admin -1 -d "$tmp"
  psql_admin -c "DROP DATABASE IF EXISTS sld_stage WITH (FORCE)" -c "ALTER DATABASE $tmp RENAME TO sld_stage"

  # Solo le cartelle pubbliche: appointments e domiciliazioni sono allegati di clienti.
  # Le prenotazioni sono state eliminate, quindi anche gli allegati di prova non servono più.
  rm -rf "$MEDIA_DIR" "$PRIVATE_DIR"
  mkdir -p "$MEDIA_DIR"
  tar tzf "$BACKUP_DIR/media.tgz" | grep -E '^media/(images|original_images|documents)/' \
    | tar xzf "$BACKUP_DIR/media.tgz" -C "$STAGE_DIR/data" -T /dev/stdin
  echo "sld_stage ripristinato e anonimizzato. Admin: $STAGE_ADMIN_USER, password in stage/.env.stage"
}

# Suite su Linux e PostgreSQL, in container paralleli con DB di test propri,
# creati e cancellati da Django. Il ruolo sld_test può solo creare DB suoi: non
# legge né modifica le tabelle dei DB sld_*.
esegui_suite() {
  local nome=$1; shift
  DATABASE_URL="postgres://sld_test:$STAGE_TEST_DB_PASSWORD@$(campo "$DB" ip):5432/suite_$nome" \
    container run --progress none --rm --name "sld-test-$nome" --network "$NET" -m 1G \
    --mount "type=bind,source=$REPO_DIR,target=/app,readonly" -e DATABASE_URL "$IMMAGINE" sh -c '
      mkdir /tmp/w && cd /app &&
      tar cf - --exclude=.git --exclude=./rudo --exclude=.env --exclude=stage/data --exclude=stage/.env.stage . | tar xf - -C /tmp/w &&
      cd /tmp/w && mkdir -p logs &&
      exec python -m pytest -q -o addopts= --tb=short -p no:cacheprovider "$@"' sh "$@"
}

suite() {
  local log esito=0 parte percorsi i=0 processi=()
  prepara_env
  prepara_db
  prepara_immagine requirements-test.txt
  if [ $# -gt 0 ]; then esegui_suite uno "$@"; return; fi
  log="$(mktemp -d)"
  # Una riga per parte. Gli stessi percorsi di pytest.ini, così un'app aggiunta lì
  # non resta fuori; tests/unit, la più lunga, si divide per peso dei file.
  (cd "$REPO_DIR" && python3 -c '
import configparser, pathlib
ini = configparser.ConfigParser()
ini.read("pytest.ini")
percorsi = ini["pytest"]["testpaths"].split()
percorsi.remove("tests/unit")
parti = [[0, []] for _ in range(3)]
for f in sorted(pathlib.Path("tests/unit").rglob("test_*.py"), key=lambda f: -f.stat().st_size):
    parte = min(parti, key=lambda p: p[0])
    parte[0] += f.stat().st_size
    parte[1].append(str(f))
for riga in [percorsi] + [p[1] for p in parti]:
    print(*riga)
') >"$log/parti"
  while read -r percorsi; do
    i=$((i + 1))
    # shellcheck disable=SC2086
    esegui_suite "$i" $percorsi >"$log/$i" 2>&1 </dev/null & processi+=($!)
  done <"$log/parti"
  for parte in "${processi[@]}"; do wait "$parte" || esito=1; done
  for parte in $(seq "$i"); do cat "$log/$parte"; done
  rm -rf "$log"
  [ "$i" -gt 0 ] || errore "nessun test da eseguire"
  return $esito
}

case "${1:-}" in
  reset-db) reset_db ;;
  test) shift; suite "$@" ;;
  up) up ;;
  down) down ;;
  logs) shift; container logs "$@" "$WEB" ;;
  *) errore "uso: stage/stage.sh reset-db|up|down|logs|test" ;;
esac
