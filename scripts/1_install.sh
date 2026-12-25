#!/bin/bash
# ===========================================
# Script di Installazione Iniziale
# Studio Legale - Wagtail CMS
# ===========================================
# Esegui questo script sul server per il primo setup, da una copia fuori da APP_DIR.
# Si può rilanciare: riprende da dove si era fermato e aggiorna il codice.
# Prerequisiti: Ubuntu/Debian, con o senza aaPanel (vedi scripts/README.md)
# ===========================================

set -e

# ═══════════════════════════════════════════════════════════════════════════
# CONFIGURAZIONE - MODIFICA QUESTI VALORI PER IL TUO PROGETTO
# ═══════════════════════════════════════════════════════════════════════════

# Dominio principale (senza www)
DOMAIN="example.com"

# Directory dove installare l'applicazione sul server
APP_DIR="/www/wwwroot/${DOMAIN}"

# Repository Git
REPO_URL="https://github.com/username/repository.git"
BRANCH="main"

# Database PostgreSQL. Se la password contiene un apostrofo, scrivila tra virgolette
DB_NAME="studio_db"
DB_USER="studio_user"
DB_PASS='CHANGE_THIS_PASSWORD'

# Python da usare (minimo 3.11.5)
PYTHON="python3"

# Servizio systemd
SERVICE_NAME="gunicorn_studio"

# ═══════════════════════════════════════════════════════════════════════════
# FINE CONFIGURAZIONE - NON MODIFICARE SOTTO QUESTA RIGA
# ═══════════════════════════════════════════════════════════════════════════

SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
SOCKET="/run/${SERVICE_NAME}/sld.sock"
SETTINGS="sld_project.settings.production"

# Nginx e il sito usano lo stesso utente: www con aaPanel, www-data altrimenti
if id www >/dev/null 2>&1; then APP_USER="www"; else APP_USER="www-data"; fi

# Colori
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'
BOLD='\033[1m'

# Funzioni helper
log_header() {
    echo ""
    echo -e "${BOLD}${BLUE}═══════════════════════════════════════════════════════════════${NC}"
    echo -e "${BOLD}${BLUE}  $1${NC}"
    echo -e "${BOLD}${BLUE}═══════════════════════════════════════════════════════════════${NC}"
}

log_step() { echo -e "${YELLOW}[$1] $2${NC}"; }
log_ok() { echo -e "${GREEN}✓ $1${NC}"; }
log_error() { echo -e "${RED}✗ $1${NC}"; }
log_info() { echo -e "${BLUE}ℹ $1${NC}"; }
log_warn() { echo -e "${YELLOW}⚠ $1${NC}"; }

# manage.py con le impostazioni di produzione e l'utente del servizio
manage() {
    (cd "$APP_DIR" && runuser -u "$APP_USER" -- env DJANGO_SETTINGS_MODULE="$SETTINGS" \
        PYTHONDONTWRITEBYTECODE=1 venv/bin/python manage.py "$@")
}

# ═══════════════════════════════════════════════════════════════════════════
# CONTROLLI PRE-INSTALLAZIONE
# ═══════════════════════════════════════════════════════════════════════════

check_configuration() {
    local errors=()

    [ "$DOMAIN" != "example.com" ] || errors+=("DOMAIN è ancora quello di esempio")
    [[ "$DOMAIN" =~ ^[a-z0-9-]+(\.[a-z0-9-]+)+$ && "$DOMAIN" != www.* ]] ||
        errors+=("DOMAIN va scritto in minuscolo, senza https:// e senza www")
    [[ "$APP_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] || errors+=("APP_DIR non può contenere spazi o caratteri speciali")
    [[ "$REPO_URL" != *username/repository* ]] || errors+=("REPO_URL è ancora quello di esempio")
    [ "$DB_PASS" != "CHANGE_THIS_PASSWORD" ] || errors+=("DB_PASS è ancora quella di esempio")

    if [ ${#errors[@]} -ne 0 ]; then
        log_error "Configurazione da completare, all'inizio di questo script:"
        printf '  - %s\n' "${errors[@]}"
        exit 1
    fi
}

check_root() {
    if [ "$EUID" -ne 0 ]; then
        log_error "Questo script deve essere eseguito come root"
        echo "  Usa: sudo bash $0"
        exit 1
    fi
}

# Un servizio di altro tipo può dipendere da permessi e socket che lo script cambierebbe:
# ci si ferma prima di toccare qualcosa, altrimenti il sito non ripartirebbe
check_service() {
    [ -f "$SERVICE_FILE" ] || return 0
    if ! grep -q "$SETTINGS" "$SERVICE_FILE" || ! grep -q "$SOCKET" "$SERVICE_FILE"; then
        log_error "Il sito non è stato installato con questa versione dello script: non ho cambiato niente"
        echo "  $SERVICE_FILE non usa $SETTINGS e $SOCKET"
        echo "  Aggiorna il sito a mano: vedi UPGRADE.md, Migrazioni Database"
        exit 1
    fi
}

check_prerequisites() {
    log_step "PRE" "Verifica prerequisiti..."

    local missing=()

    if ! command -v "$PYTHON" >/dev/null 2>&1; then
        missing+=("python3" "python3-venv")
    elif ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 11, 5))'; then
        log_error "Serve Python 3.11.5 o successivo, $PYTHON è $("$PYTHON" -c 'import platform; print(platform.python_version())')"
        echo "  Installane uno più recente e scrivilo in PYTHON, all'inizio di questo script"
        exit 1
    elif ! "$PYTHON" -c 'import ensurepip' 2>/dev/null; then
        missing+=("python3-venv")
    fi
    command -v git >/dev/null 2>&1 || missing+=("git")
    command -v curl >/dev/null 2>&1 || missing+=("curl")
    command -v psql >/dev/null 2>&1 || missing+=("postgresql")
    command -v nginx >/dev/null 2>&1 || [ -x /www/server/nginx/sbin/nginx ] || missing+=("nginx")
    # Riconosce il tipo degli allegati: senza, il sito li rifiuta
    ldconfig -p | grep -q 'libmagic\.so\.1' || missing+=("libmagic1")

    if [ ${#missing[@]} -ne 0 ]; then
        log_error "Pacchetti mancanti: ${missing[*]}"
        echo ""
        echo "  Installa con:"
        echo "  apt update && apt install -y ${missing[*]}"
        exit 1
    fi

    log_ok "Tutti i prerequisiti presenti"
}

# ═══════════════════════════════════════════════════════════════════════════
# FUNZIONI DI INSTALLAZIONE
# ═══════════════════════════════════════════════════════════════════════════

install_database() {
    log_step "1/8" "Configurazione PostgreSQL..."

    # La password passa dall'ambiente: tra gli argomenti la vedrebbe chiunque sia sul server
    (cd / && DB_PASS="$DB_PASS" runuser -u postgres -- \
        psql -X -q -v ON_ERROR_STOP=1 -v name="$DB_NAME" -v owner="$DB_USER" << 'SQL'
\set password `printenv DB_PASS`
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'owner', :'password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'owner') \gexec
SELECT format('CREATE DATABASE %I OWNER %I ENCODING ''UTF8'' TEMPLATE template0', :'name', :'owner')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'name') \gexec
SQL
    )

    log_ok "Database '$DB_NAME' pronto"
}

install_app_directory() {
    log_step "2/8" "Creazione directory applicazione..."

    mkdir -p "$APP_DIR"
    chown root:root "$APP_DIR"
    log_ok "Directory pronta: $APP_DIR"
}

install_code() {
    log_step "3/8" "Download del codice..."

    cd "$APP_DIR"

    # Non git clone: aaPanel crea la cartella con dentro alcuni suoi file
    if [ ! -d ".git" ]; then
        git init --quiet --initial-branch="$BRANCH"
        git remote add origin "$REPO_URL"
    fi
    git fetch --quiet origin "$BRANCH"
    # Solo in avanti: se sul server ci sono modifiche che verrebbero perse, si ferma
    if ! git merge --quiet --ff-only FETCH_HEAD; then
        log_error "Codice non aggiornato: in $APP_DIR ci sono modifiche o file che il nuovo codice sovrascriverebbe"
        echo "  Controlla con: git -C $APP_DIR status"
        exit 1
    fi

    log_ok "Codice alla versione $(git rev-parse --short HEAD)"
}

install_virtualenv() {
    log_step "4/8" "Ambiente Python e dipendenze..."

    cd "$APP_DIR"
    [ -x "venv/bin/pip" ] || "$PYTHON" -m venv venv
    venv/bin/pip install --quiet --upgrade pip
    venv/bin/pip install --quiet -r requirements.txt

    # Il codice resta di root: il sito scrive solo in queste cartelle
    mkdir -p media static logs private_media
    chown -R "$APP_USER:$APP_USER" media static logs private_media
    chmod 700 private_media
    log_ok "Dipendenze installate"
}

install_env_file() {
    log_step "5/8" "Configurazione file .env..."

    cd "$APP_DIR"

    if [ ! -f ".env" ]; then
        (umask 077 && DOMAIN="$DOMAIN" DB_NAME="$DB_NAME" DB_USER="$DB_USER" DB_PASS="$DB_PASS" \
            "$PYTHON" - > .env.nuovo << 'PY'
import os
import re
import secrets
from urllib.parse import quote

domain, name, user, password = (os.environ[key] for key in ('DOMAIN', 'DB_NAME', 'DB_USER', 'DB_PASS'))
values = {
    'SECRET_KEY': secrets.token_urlsafe(50),
    'ALLOWED_HOSTS': f'{domain},www.{domain}',
    'WAGTAILADMIN_BASE_URL': f'https://{domain}',
    'DATABASE_URL': 'postgres://{}:{}@localhost:5432/{}'.format(*(quote(v, safe='') for v in (user, password, name))),
    # Spenti finché non ci sono le credenziali: intanto le richieste arrivano come "Da ricontattare"
    'PAYPAL_MODE': 'off',
    'GOOGLE_CALENDAR_ICAL_URL': '',
}
with open('.env.example', encoding='utf-8') as example:
    text = example.read()
for key, value in values.items():
    text, found = re.subn(rf'^{key}=.*$', lambda _: f'{key}={value}', text, flags=re.MULTILINE)
    if found != 1:
        raise SystemExit(f'{key} non trovata in .env.example')
print(text, end='')
PY
        )
        mv .env.nuovo .env
        log_ok "File .env creato con chiave segreta, dominio e database"
    fi
    chown "root:$APP_USER" .env
    chmod 640 .env

    # Con la posta di esempio migrate si ferma: avvisi e conferme non partirebbero
    if grep -qE '^(EMAIL_HOST|DEFAULT_FROM_EMAIL)=.*(smtp\.|@)example\.' .env; then
        log_header "INSTALLAZIONE IN PAUSA"
        echo ""
        log_warn "Manca la posta. Completa il file .env:"
        echo -e "     ${YELLOW}nano $APP_DIR/.env${NC}"
        echo ""
        echo "  - EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, DEFAULT_FROM_EMAIL"
        echo "  - se le hai già: credenziali PayPal o Stripe, calendario Google"
        echo ""
        echo "  Poi rilancia questo script: riprende da qui."
        echo ""
        exit 1
    fi
    log_ok "File .env pronto"
}

install_django_setup() {
    log_step "6/8" "Setup Django (migrate + collectstatic)..."

    manage migrate --noinput
    # Il sito nasce come "localhost": sitemap e link delle email uscirebbero sbagliati
    manage shell --no-imports -c "from wagtail.models import Site
Site.objects.filter(is_default_site=True, hostname='localhost').update(hostname='$DOMAIN', port=443)"
    log_ok "Migrazioni applicate"

    manage collectstatic --noinput --verbosity 0
    log_ok "File statici raccolti"
}

install_superuser() {
    log_step "7/8" "Creazione superuser admin..."

    local exists
    exists=$(manage shell --no-imports -c \
        "from django.contrib.auth import get_user_model as m; print(m().objects.filter(is_superuser=True).exists())")

    if [ "$exists" = "True" ]; then
        log_info "Superuser già esistente"
        return 0
    fi

    echo ""
    log_warn "Crea un superuser per l'admin:"
    manage createsuperuser
}

install_gunicorn_service() {
    log_step "8/8" "Servizio Gunicorn..."

    if [ -f "$SERVICE_FILE" ]; then
        log_info "Servizio già configurato, resta com'è: $SERVICE_FILE"
    else
        cat > "$SERVICE_FILE" << EOF
[Unit]
Description=Gunicorn daemon for Studio Legale
Wants=postgresql.service
After=network.target postgresql.service

[Service]
User=$APP_USER
Group=$APP_USER
WorkingDirectory=$APP_DIR
RuntimeDirectory=$SERVICE_NAME
Environment="DJANGO_SETTINGS_MODULE=$SETTINGS"
ExecStart=$APP_DIR/venv/bin/gunicorn --workers 3 --bind unix:$SOCKET sld_project.wsgi:application
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
        systemctl daemon-reload
        systemctl enable --quiet "$SERVICE_NAME"
    fi
    systemctl restart "$SERVICE_NAME"

    # Il sito risponde davvero? Senza passare da Nginx, che può non essere ancora pronto
    local status
    for _ in {1..30}; do
        status=$(curl -s -o /dev/null -w '%{http_code}' --unix-socket "$SOCKET" \
            -H "Host: $DOMAIN" -H "X-Forwarded-Proto: https" http://localhost/admin/login/ || true)
        [ "$status" != "200" ] || break
        sleep 1
    done
    if [ "$status" != "200" ]; then
        log_error "Il servizio è partito ma il sito non risponde (codice $status)"
        echo "  Controlla con: journalctl -u $SERVICE_NAME -n 50"
        exit 1
    fi
    log_ok "Servizio Gunicorn attivo"
}

# ═══════════════════════════════════════════════════════════════════════════
# CONFIGURAZIONE NGINX (DA APPLICARE A MANO)
# ═══════════════════════════════════════════════════════════════════════════

fill_nginx() {
    sed -e "s|DOMAIN_PLACEHOLDER|$DOMAIN|g" -e "s|APP_DIR_PLACEHOLDER|$APP_DIR|g" -e "s|SOCKET_PLACEHOLDER|$SOCKET|g"
}

show_nginx_http() {
    fill_nginx << 'EOF'
# HTTP: verifica del certificato, il resto passa a HTTPS
server {
    listen 80;
    listen [::]:80;
    server_name DOMAIN_PLACEHOLDER www.DOMAIN_PLACEHOLDER;

    location ^~ /.well-known/acme-challenge/ { root APP_DIR_PLACEHOLDER; }
    location / { return 301 https://DOMAIN_PLACEHOLDER$request_uri; }
}
EOF
}

show_nginx_https() {
    fill_nginx << 'EOF'
# Redirect www → naked domain
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name www.DOMAIN_PLACEHOLDER;

    ssl_certificate /etc/letsencrypt/live/DOMAIN_PLACEHOLDER/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/DOMAIN_PLACEHOLDER/privkey.pem;

    return 301 https://DOMAIN_PLACEHOLDER$request_uri;
}

# Main server block
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name DOMAIN_PLACEHOLDER;

    ssl_certificate /etc/letsencrypt/live/DOMAIN_PLACEHOLDER/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/DOMAIN_PLACEHOLDER/privkey.pem;

    server_tokens off;

    # Allegati: senza questa riga Nginx rifiuta quelli oltre 1 MB
    client_max_body_size 25M;

    gzip on;
    gzip_types text/css application/javascript application/json image/svg+xml;

    location /static/ {
        alias APP_DIR_PLACEHOLDER/static/;
        expires 30d;
        add_header Cache-Control "public, immutable";
    }

    # Allegati dei clienti: si scaricano solo dall'admin
    location ^~ /media/appointments/ { return 404; }
    location ^~ /media/domiciliazioni/ { return 404; }
    location ^~ /private_media/ { return 404; }

    location /media/ {
        alias APP_DIR_PLACEHOLDER/media/;
        expires 7d;
    }

    location / {
        proxy_pass http://unix:SOCKET_PLACEHOLDER;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
EOF
}

show_next_steps() {
    log_header "PROSSIMI PASSI"
    echo ""
    echo "  Restano Nginx e il certificato. Con aaPanel crea il sito e il certificato dal"
    echo "  pannello, poi riporta nella sua configurazione le righe del passo 3."
    echo ""
    echo -e "${CYAN}1. In un file nuovo della configurazione Nginx:${NC}"
    echo ""
    show_nginx_http
    echo ""
    echo -e "${CYAN}2. Ricarica Nginx e richiedi il certificato (serve il pacchetto certbot):${NC}"
    echo ""
    echo "nginx -t && systemctl reload nginx"
    echo "certbot certonly --webroot -w $APP_DIR -d $DOMAIN -d www.$DOMAIN --deploy-hook 'systemctl reload nginx'"
    echo ""
    echo -e "${CYAN}3. Nello stesso file aggiungi, poi ricarica Nginx:${NC}"
    echo ""
    show_nginx_https
    echo ""
    echo -e "${CYAN}4. Facoltativo, pagine e testi di esempio da personalizzare:${NC}"
    echo ""
    echo "cd $APP_DIR && runuser -u $APP_USER -- env DJANGO_SETTINGS_MODULE=$SETTINGS venv/bin/python manage.py setup_demo_data"
    echo ""
    echo -e "${CYAN}5. Entra in https://$DOMAIN/admin/, compila Impostazioni Studio e verifica il sito:${NC}"
    echo ""
    echo "bash $APP_DIR/scripts/2_verifiche.sh $DOMAIN"
    echo ""
}

# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════

main() {
    echo ""
    echo -e "${BOLD}${CYAN}  Installazione Studio Legale - Wagtail CMS${NC}"
    echo ""

    check_configuration
    check_root

    # Mostra configurazione
    echo -e "${CYAN}Configurazione:${NC}"
    echo "  Dominio:     $DOMAIN"
    echo "  App Dir:     $APP_DIR"
    echo "  Repository:  $REPO_URL"
    echo "  Branch:      $BRANCH"
    echo "  Database:    $DB_NAME"
    echo "  Utente:      $APP_USER"
    echo ""

    # Conferma
    read -p "Procedere con l'installazione? (y/N) " -n 1 -r
    echo ""
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Installazione annullata."
        exit 0
    fi

    log_header "CONTROLLI"
    check_service
    check_prerequisites

    log_header "INSTALLAZIONE"
    install_database
    install_app_directory
    install_code
    install_virtualenv
    install_env_file
    install_django_setup
    install_superuser
    install_gunicorn_service

    log_header "INSTALLAZIONE COMPLETATA"
    show_next_steps
}

# Esegui, tranne quando i test caricano solo le funzioni
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
