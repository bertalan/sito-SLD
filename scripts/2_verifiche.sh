#!/bin/bash
# ═══════════════════════════════════════════════════════════════════════════
# Script di Verifica Produzione - Studio Legale Wagtail CMS
# ═══════════════════════════════════════════════════════════════════════════
# Uso: bash 2_verifiche.sh miodominio.it
# Legge soltanto, una richiesta alla volta. Richiede: curl, openssl
# ═══════════════════════════════════════════════════════════════════════════

# Non usare set -e: un controllo fallito non deve fermare gli altri

# Dominio da verificare: il primo argomento, altrimenti questo (senza www)
DOMAIN="${1:-example.com}"

DOMAIN="${DOMAIN#*://}"
DOMAIN="${DOMAIN%%/*}"
DOMAIN="${DOMAIN#www.}"
BASE_URL="https://${DOMAIN}"

# Colori
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'
BOLD='\033[1m'

# Contatori
PASS=0
FAIL=0
WARN=0

# Funzioni helper
print_header() {
    echo ""
    echo -e "${BOLD}${BLUE}═══════════════════════════════════════════════════════════════${NC}"
    echo -e "${BOLD}${BLUE}  $1${NC}"
    echo -e "${BOLD}${BLUE}═══════════════════════════════════════════════════════════════${NC}"
}

pass() { echo -e "  ${GREEN}✓${NC} $1"; PASS=$((PASS + 1)); }
fail() { echo -e "  ${RED}✗${NC} $1"; FAIL=$((FAIL + 1)); }
warn() { echo -e "  ${YELLOW}⚠${NC} $1"; WARN=$((WARN + 1)); }
info() { echo -e "  ${BLUE}ℹ${NC} $1"; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

CURL=(curl -sS --max-time 30)

# Una richiesta. Corpo in $BODY, intestazioni in $HEADERS, più CODE, LOCATION, IP, TTFB e HTTP
fetch() {
    local result
    : > "$TMP/headers"; : > "$TMP/body"
    result=$("${CURL[@]}" --compressed -D "$TMP/headers" -o "$TMP/body" \
        -w '%{http_code}|%{redirect_url}|%{remote_ip}|%{time_starttransfer}|%{http_version}' "$1" 2>"$TMP/error")
    CURL_EXIT=$?
    IFS='|' read -r CODE LOCATION IP TTFB HTTP <<< "$result"
    HEADERS=$(LC_ALL=C tr -d '\r' < "$TMP/headers")
    # Su una riga sola: un tag può andare a capo
    BODY=$(LC_ALL=C tr -d '\0\r' < "$TMP/body" | LC_ALL=C tr '\n\t' '  ')
    sleep 0.3  # un firewall può bloccare chi fa troppe richieste ravvicinate
}

# Valore di un'intestazione dell'ultima richiesta
header() {
    echo "$HEADERS" | grep -i "^$1:" | head -1 | cut -d: -f2- | clean
}

# Toglie gli spazi in più. Non con xargs, che si ferma su un apostrofo
clean() {
    sed -E "s/[[:space:]]+/ /g; s/^ //; s/ $//; s/&#x27;|&#39;/'/g; s/&quot;/\"/g; s/&amp;/\&/g"
}

# Contenuto di un meta tag della homepage: meta 'name="description"'
meta() {
    echo "$HOME_BODY" | grep -oE "<meta[^>]*$1[^>]*>" | head -1 | grep -oE 'content="[^"]*"' | cut -d'"' -f2 | clean
}

# Indirizzo completo di un link della homepage
absolute() {
    case "$1" in
        http://*|https://*) echo "$1" ;;
        //*) echo "https:$1" ;;
        *) echo "${BASE_URL}/${1#/}" ;;
    esac
}

# Un indirizzo è del sito, con o senza www?
own_address() {
    [[ "$1" == "https://${DOMAIN}"* || "$1" == "https://www.${DOMAIN}"* ]]
}

check_resource() {
    fetch "$2"
    if [ "$CODE" = "200" ]; then pass "$1 accessibile"; else fail "$1 non accessibile (${CODE}): $2"; fi
}

# ═══════════════════════════════════════════════════════════════════════════
# 1. CONNETTIVITÀ E REDIRECT
# ═══════════════════════════════════════════════════════════════════════════
check_connection() {
    print_header "1. CONNETTIVITÀ E REDIRECT"

    fetch "${BASE_URL}/"
    case "$CURL_EXIT" in
        35|51|58|60)
            fail "Certificato non valido per ${DOMAIN}: $(head -1 "$TMP/error")"
            info "Gli altri controlli proseguono senza verificare il certificato"
            CURL+=(-k)
            fetch "${BASE_URL}/"
            ;;
        0) pass "Certificato valido per ${DOMAIN}" ;;
    esac
    HOME_BODY="$BODY"
    HOME_HEADERS="$HEADERS"

    if [ "$CODE" != "200" ]; then
        fail "Homepage non disponibile (codice ${CODE:-000}) $(head -1 "$TMP/error")"
        return 1
    fi
    pass "Homepage → 200 OK (${IP})"

    local ms
    ms=$(awk -v t="$TTFB" 'BEGIN { printf "%d", t * 1000 }')
    if [ "$ms" -lt 500 ]; then
        pass "Tempo di risposta: ${ms} ms"
    elif [ "$ms" -lt 1000 ]; then
        warn "Tempo di risposta: ${ms} ms (meglio sotto 500)"
    else
        fail "Tempo di risposta: ${ms} ms (troppo lento, oltre 1000)"
    fi

    if [ "$HTTP" = "2" ] || [ "$HTTP" = "3" ]; then
        pass "HTTP/${HTTP} attivo"
    elif curl -V | grep -q HTTP2; then
        warn "HTTP/2 non attivo (HTTP/${HTTP})"
    else
        info "HTTP/2 non verificabile: questo curl non lo supporta"
    fi

    fetch "http://${DOMAIN}/"
    if [[ "$CODE" =~ ^30[1278]$ && "$LOCATION" == https://* ]]; then
        pass "HTTP → HTTPS (${CODE})"
    else
        fail "HTTP non porta a HTTPS (codice ${CODE}, verso: ${LOCATION:-nessuno})"
    fi

    fetch "https://www.${DOMAIN}/"
    if [ "$CURL_EXIT" -ne 0 ]; then
        fail "www.${DOMAIN} non raggiungibile: $(head -1 "$TMP/error")"
    elif [[ "$CODE" =~ ^30[18]$ && "$LOCATION" == "https://${DOMAIN}/"* ]]; then
        pass "www → dominio principale (${CODE})"
    elif [ "$CODE" = "200" ]; then
        fail "www mostra il sito invece del redirect (contenuto duplicato per i motori di ricerca)"
    else
        warn "www risponde ${CODE}, verso: ${LOCATION:-nessuno}"
    fi
}

# ═══════════════════════════════════════════════════════════════════════════
# 2. SSL/TLS
# ═══════════════════════════════════════════════════════════════════════════

# Il server accetta una versione di TLS? Conta il cifrario concordato: openssl scrive il nome
# della versione anche se è rifiutata, e sul Mac esce con errore anche se il collegamento riesce
tls() {
    openssl s_client "$1" -servername "$DOMAIN" -connect "${DOMAIN}:443" </dev/null >"$TMP/tls" 2>/dev/null
    grep 'Cipher is' "$TMP/tls" | grep -qv '(NONE)' && cp "$TMP/tls" "$TMP/cert"
}

check_ssl() {
    print_header "2. SSL/TLS"

    if tls -tls1_3; then pass "TLS 1.3 supportato"; else warn "TLS 1.3 non supportato"; fi
    if tls -tls1_2; then pass "TLS 1.2 supportato"; else fail "TLS 1.2 non supportato"; fi

    local expiry
    expiry=$(openssl x509 -noout -enddate -in "$TMP/cert" 2>/dev/null | cut -d= -f2)
    if [ -z "$expiry" ]; then
        fail "Scadenza del certificato non leggibile"
    elif openssl x509 -noout -checkend $((21 * 86400)) -in "$TMP/cert" >/dev/null; then
        pass "Certificato valido fino al ${expiry}"
    elif openssl x509 -noout -checkend $((7 * 86400)) -in "$TMP/cert" >/dev/null; then
        warn "Il certificato scade tra meno di 21 giorni: ${expiry}"
    else
        fail "Certificato scaduto o in scadenza entro 7 giorni: ${expiry}"
    fi
}

# ═══════════════════════════════════════════════════════════════════════════
# 3. SECURITY HEADERS
# ═══════════════════════════════════════════════════════════════════════════
check_security_headers() {
    print_header "3. SECURITY HEADERS"

    HEADERS="$HOME_HEADERS"
    local name value

    value=$(header strict-transport-security)
    if [ -n "$value" ]; then pass "HSTS: ${value}"; else fail "Strict-Transport-Security mancante"; fi

    for name in X-Content-Type-Options X-Frame-Options Referrer-Policy Content-Security-Policy; do
        value=$(header "$name")
        if [ -n "$value" ]; then pass "${name}: ${value:0:60}"; else warn "${name} mancante"; fi
    done

    value=$(header server)
    if [[ "$value" =~ /[0-9]|gunicorn ]]; then
        warn "L'intestazione Server mostra la versione: ${value}"
    else
        pass "Versione del server nascosta (${value:-nessuna intestazione})"
    fi
}

# ═══════════════════════════════════════════════════════════════════════════
# 4. FILE STATICI
# ═══════════════════════════════════════════════════════════════════════════
check_static_files() {
    print_header "4. FILE STATICI"

    local path value

    value=$(echo "$HOME_HEADERS" | grep -i '^content-encoding:' | cut -d: -f2- | clean)
    if [ -n "$value" ]; then pass "Compressione attiva: ${value}"; else warn "Compressione non attiva"; fi

    # Un file qualsiasi del sito: se /static/ non funziona mancano anche tutti gli altri
    path=$(echo "$HOME_BODY" | grep -oE '(href|src)="[^"]*/static/[^"]+\.(css|js)[^"]*"' | head -1 | cut -d'"' -f2)
    if [ -n "$path" ]; then
        check_resource "/static/ (${path##*/})" "$(absolute "$path")"
        value=$(header cache-control)
        if [ -n "$value" ]; then pass "Cache-Control: ${value}"; else warn "Cache-Control mancante sui file statici"; fi
    else
        warn "Nessun file di /static/ nella homepage"
    fi

    path=$(echo "$HOME_BODY" | grep -oE 'src="[^"]*logo[^"]*\.(svg|png|jpe?g|webp)[^"]*"' | head -1 | cut -d'"' -f2)
    if [ -n "$path" ]; then check_resource "Logo" "$(absolute "$path")"; fi

    path=$(echo "$HOME_BODY" | grep -oE '<link[^>]*rel="(shortcut )?icon"[^>]*>' | head -1 |
        grep -oE 'href="[^"]*"' | cut -d'"' -f2)
    if [ -n "$path" ]; then
        check_resource "Favicon" "$(absolute "$path")"
    else
        warn "Favicon mancante: caricala in Impostazioni Studio"
    fi
}

# ═══════════════════════════════════════════════════════════════════════════
# 5. SEO & META TAGS
# ═══════════════════════════════════════════════════════════════════════════
check_seo() {
    print_header "5. SEO & META TAGS"

    local value property

    value=$(echo "$HOME_BODY" | grep -oE '<title[^>]*>[^<]*</title>' | head -1 | sed -E 's/<[^>]*>//g' | clean)
    if [ -z "$value" ]; then
        fail "Tag <title> mancante o vuoto"
    elif [ "${#value}" -le 60 ]; then
        pass "Title (${#value} caratteri): ${value}"
    else
        warn "Title troppo lungo (${#value} caratteri): ${value:0:60}..."
    fi

    value=$(meta 'name="description"')
    if [ -z "$value" ]; then
        fail "Meta description mancante"
    elif [ "${#value}" -le 160 ]; then
        pass "Meta description (${#value} caratteri)"
    else
        warn "Meta description troppo lunga (${#value} caratteri)"
    fi

    value=$(meta 'name="robots"')
    if [[ "$value" == *noindex* ]]; then
        fail "Meta robots: ${value}. I motori di ricerca ignorano il sito"
    else
        pass "Meta robots: ${value:-non indicato, vale index,follow}"
    fi

    value=$(echo "$HOME_BODY" | grep -oE '<link[^>]*rel="canonical"[^>]*>' | head -1 | grep -oE 'href="[^"]*"' | cut -d'"' -f2)
    if [ -z "$value" ]; then
        warn "Canonical mancante"
    elif own_address "$value"; then
        pass "Canonical: ${value}"
    else
        fail "Canonical di un altro dominio: ${value}"
    fi

    for property in title description type; do
        if [ -n "$(meta "property=\"og:${property}\"")" ]; then
            pass "og:${property} presente"
        else
            warn "og:${property} mancante"
        fi
    done

    value=$(meta 'property="og:image"')
    if [ -n "$value" ]; then check_resource "og:image" "$(absolute "$value")"; else warn "og:image mancante"; fi
}

# ═══════════════════════════════════════════════════════════════════════════
# 6. SCHEMA.ORG JSON-LD
# ═══════════════════════════════════════════════════════════════════════════
check_schema_org() {
    print_header "6. SCHEMA.ORG JSON-LD"

    local jsonld field
    jsonld=$(echo "$HOME_BODY" | grep -oE '<script type="application/ld\+json">[^<]+</script>' | head -1)
    if [ -z "$jsonld" ]; then
        fail "Nessun JSON-LD nella homepage"
        return
    fi

    if [[ "$jsonld" == *'"LegalService"'* ]]; then pass "LegalService presente"; else fail "LegalService mancante"; fi
    for field in streetAddress postalCode addressLocality telephone; do
        if echo "$jsonld" | grep -qE "\"${field}\": *\"[^\"]"; then
            pass "${field} presente"
        else
            warn "${field} mancante: compila Impostazioni Studio"
        fi
    done
}

# ═══════════════════════════════════════════════════════════════════════════
# 7. RISORSE SEO
# ═══════════════════════════════════════════════════════════════════════════
check_seo_resources() {
    print_header "7. ROBOTS E SITEMAP"

    local value count

    fetch "${BASE_URL}/robots.txt"
    if [ "$CODE" = "200" ]; then
        if tr -d '\r' < "$TMP/body" | grep -qE '^Disallow:[[:space:]]*/[[:space:]]*$'; then
            fail "robots.txt blocca tutto il sito (Disallow: /)"
        else
            pass "robots.txt accessibile"
        fi
        value=$(tr -d '\r' < "$TMP/body" | grep -i '^Sitemap:' | head -1 | cut -d: -f2- | clean)
        if [ -z "$value" ]; then
            warn "Sitemap non indicata in robots.txt"
        elif own_address "$value"; then
            pass "Sitemap indicata: ${value}"
        else
            fail "Sitemap di un altro dominio in robots.txt: ${value}"
        fi
    else
        warn "robots.txt non trovato (${CODE})"
    fi

    fetch "${BASE_URL}/sitemap.xml"
    if [ "$CODE" = "200" ]; then
        count=$(echo "$BODY" | grep -o '<loc>' | wc -l | clean)
        value=$(echo "$BODY" | grep -oE '<loc>[^<]*</loc>' | head -1 | sed -E 's/<[^>]*>//g' | clean)
        if [ "$count" -eq 0 ]; then
            fail "sitemap.xml senza pagine"
        elif own_address "$value"; then
            pass "sitemap.xml con ${count} pagine"
        else
            fail "sitemap.xml con indirizzi di un altro dominio: ${value}"
        fi
    else
        warn "sitemap.xml non trovata (${CODE})"
    fi
}

# ═══════════════════════════════════════════════════════════════════════════
# 8. PAGINE COLLEGATE DALLA HOMEPAGE
# ═══════════════════════════════════════════════════════════════════════════
check_pages() {
    print_header "8. PAGINE COLLEGATE DALLA HOMEPAGE"

    # Fino a due livelli. La homepage è già verificata
    local links link
    links=$(echo "$HOME_BODY" | grep -oE 'href="/[^/"#?][^"#?]*"' | cut -d'"' -f2 |
        grep -vE '^/(static|media|admin)|favicon' | awk -F/ 'NF <= 4' | sort -u)
    [ -n "$links" ] || warn "Nessuna pagina collegata"

    for link in $links; do
        fetch "${BASE_URL}${link}"
        case "$CODE" in
            200) pass "${link} → 200 OK" ;;
            30?) info "${link} → ${CODE} → ${LOCATION}" ;;
            *) fail "${link} → ${CODE}" ;;
        esac
    done
}

# ═══════════════════════════════════════════════════════════════════════════
# 9. CONFIGURAZIONE DI PRODUZIONE
# ═══════════════════════════════════════════════════════════════════════════
check_production() {
    print_header "9. CONFIGURAZIONE DI PRODUZIONE"

    fetch "${BASE_URL}/pagina-che-non-esiste-12345/"
    if [ "$CODE" != "404" ]; then
        fail "Una pagina inesistente risponde ${CODE} invece di 404"
    elif [[ "$BODY" == *"DEBUG = True"* ]]; then
        fail "Il sito è in modalità di sviluppo (DEBUG attivo): gli errori mostrano codice e impostazioni"
    else
        pass "Pagina 404 del sito, DEBUG spento"
    fi

    # Allegati dei clienti, password e codice
    local path
    for path in /media/appointments/ /media/domiciliazioni/ /private_media/ /.env /.git/config; do
        fetch "${BASE_URL}${path}"
        case "$CODE" in
            403|404|410|444) pass "${path} non raggiungibile (${CODE})" ;;
            200) fail "${path} è raggiungibile da chiunque" ;;
            *) warn "${path} risponde ${CODE:-000}" ;;
        esac
    done
}

# ═══════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════
main() {
    echo ""
    echo -e "${BOLD}${CYAN}  VERIFICA PRODUZIONE - Studio Legale${NC}"
    echo "  $(date '+%Y-%m-%d %H:%M:%S')  ${BASE_URL}"

    if [ "$DOMAIN" = "example.com" ]; then
        echo ""
        echo "  Indica il dominio da verificare: bash $0 miodominio.it"
        exit 2
    fi
    for cmd in curl openssl; do
        command -v "$cmd" >/dev/null || { echo "  Manca il comando $cmd"; exit 2; }
    done

    if check_connection; then
        check_ssl
        check_security_headers
        check_static_files
        check_seo
        check_schema_org
        check_seo_resources
        check_pages
        check_production
    fi

    print_header "RIEPILOGO"
    echo ""
    echo -e "  ${GREEN}✓ Passati:${NC}  ${PASS}"
    echo -e "  ${YELLOW}⚠ Warning:${NC} ${WARN}"
    echo -e "  ${RED}✗ Falliti:${NC}  ${FAIL}"
    echo ""
    echo -e "  ${BOLD}Score: $((PASS * 100 / (PASS + WARN + FAIL)))%${NC}"

    if [ "$FAIL" -gt 0 ]; then
        echo -e "  ${RED}Problemi da risolvere: ${FAIL}${NC}"
        exit 1
    elif [ "$WARN" -gt 0 ]; then
        echo -e "  ${YELLOW}Warning da valutare: ${WARN}${NC}"
    else
        echo -e "  ${GREEN}Tutto OK! 🎉${NC}"
    fi
}

# Esegui, tranne quando i test caricano solo le funzioni
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main; fi
