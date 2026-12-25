# Test E2E per Cookie Banner, Accessibilità, Navigazione Mobile e Prenotazione

## Setup

1. Installa le dipendenze:
```bash
pip install -r requirements-test.txt
playwright install chromium   # se manca, i test usano Chrome
```

2. Assicurati che il server Django sia in esecuzione:
```bash
docker compose up -d
# oppure
python manage.py runserver
```

## Esecuzione Test

### Tutti i test
```bash
cd tests/e2e
pytest -v -n 4  # con 4 worker paralleli
```

### Sullo STAGE
```bash
stage/stage.sh up
cd tests/e2e
BASE_URL=http://localhost:8010 pytest -v -n 4
```

Quattro test di Matomo vengono saltati dove le statistiche sono spente, come sullo STAGE.

### Solo test cookie banner
```bash
pytest test_cookie_banner.py -v
```

### Solo test widget accessibilità
```bash
pytest test_accessibility_widget.py -v
```

### Solo test interazioni complete
```bash
pytest test_complete_interactions.py -v
```

### Solo test menu mobile (hamburger)
```bash
pytest test_mobile_navigation.py -v
```

### Solo test modulo di prenotazione
```bash
pytest test_booking_form.py -v
```

### Test su viewport specifico
```bash
# Solo mobile
pytest -v -k "mobile"

# Solo desktop
pytest -v -k "desktop"

# Solo tablet
pytest -v -k "tablet"

# Solo iPhone 15 Pro e Pro Max
pytest -v -k "iphone_15_pro"
```

### Test con browser visibile (debugging)
Le opzioni `--headed` e `--slowmo` di pytest-playwright qui non hanno effetto: il browser lo apre la fixture `browser` di `conftest.py`. Per vedere le azioni, lì cambia `headless=True` in `headless=False, slow_mo=500` (due righe).

## Struttura Test

### test_cookie_banner.py
- **TestCookieBannerDisplay**: Visualizzazione banner su tutti i viewport
- **TestCookieBannerButtons**: Funzionalità pulsanti (rifiuta, accetta, personalizza)
- **TestCookieBannerAccessibility**: ARIA, tastiera, modalità contrasto
- **TestCookieBannerWithOtherScripts**: Interazioni con Tailwind, Lucide, GA4
- **TestCookieBannerPersistence**: Persistenza consenso tra pagine/reload
- **TestCookieBannerKeyboard**: Navigazione Tab, Enter, Space
- **TestCookieBannerTiming**: Double click, click durante animazione

### test_accessibility_widget.py
- **TestAccessibilityWidgetDisplay**: Visualizzazione widget e pannello
- **TestFontSizeControls**: Aumento/diminuzione font, limiti min/max
- **TestContrastModes**: Normale, alto, invertito, esclusività
- **TestToggleSwitches**: Tutti i toggle (link, focus, motion, lettura, cursore)
- **TestResetFunctionality**: Reset pannello e reset emergenza
- **TestPersistence**: Salvataggio/ripristino preferenze
- **TestAccessibilityWidgetWithCookieBanner**: Interazione widget-banner
- **TestKeyboardAccessibility**: Enter, Escape, Tab navigation
- **TestWidgetIsolation**: Isolamento da filtri CSS

### test_complete_interactions.py
- **TestCompleteUserFlows**: Flussi utente completi
- **TestAllContrastCombinations**: Tutte le combo contrasto + cookie
- **TestAllToggleCombinations**: Tutti i toggle + cookie banner
- **TestEdgeCases**: Casi limite (click rapidi, reload durante animazione)
- **TestMobileSpecific**: Touch, landscape, scroll
- **TestTabletSpecific**: Layout portrait/landscape
- **TestScriptInterference**: Senza Lucide, senza Tailwind, errori JS

### test_matomo_tracking.py
- **TestMatomoTracking**: Caricamento e comandi di Matomo durante la visita
  - `test_matomo_script_loads_with_consent`: Verifica caricamento script dopo consenso
  - `test_matomo_paq_commands_queued`: Verifica comandi _paq eseguiti
  - `test_matomo_tracker_url_configured`: Verifica configurazione tracker URL
  - `test_matomo_noscript_fallback_present`: Verifica fallback noscript
  - `test_visitor_journey_tracking`: Simula percorso multi-pagina
  - `test_console_logs_for_matomo_errors`: Verifica assenza errori JS
  - `test_init_matomo_function_callable`: Verifica funzione initMatomo
- **TestMatomoWithRealConfig**: Test con il server Matomo configurato nel sito
  - `test_matomo_server_reachable`: Verifica le risposte del server; se non ne arrivano il test passa lo stesso

### test_booking_form.py
- Cosa invia il modulo di prenotazione. La richiesta viene intercettata: sul server non resta nessuna prenotazione

### test_mobile_navigation.py
- **TestMobileMenuBasic**: Apertura/chiusura menu hamburger, navigazione link
- **TestMobileMenuAccessibility**: Attributi ARIA, gestione focus tastiera
- **TestMobileMenuZIndex**: Overlay fullscreen, z-index corretto sopra nav
- **TestMobileMenuNoJSErrors**: Assenza errori JavaScript durante interazioni
- **TestDesktopMenuHidden**: Verifica hamburger nascosto su desktop

## Viewport Testati

### Viewport generali (cookie, accessibilità, interazioni)

| Nome | Larghezza | Altezza | Dispositivo |
|------|-----------|---------|-------------|
| mobile_portrait | 375px | 667px | iPhone SE |
| mobile_landscape | 667px | 375px | iPhone landscape |
| tablet_portrait | 768px | 1024px | iPad portrait |
| tablet_landscape | 1024px | 768px | iPad landscape |
| desktop_small | 1280px | 800px | Laptop |
| desktop_large | 1920px | 1080px | Full HD |

### Viewport menu mobile (test_mobile_navigation.py)

| Nome | Larghezza | Altezza | Dispositivo |
|------|-----------|---------|-------------|
| iphone_se | 375px | 667px | iPhone SE |
| iphone_15_pro | 393px | 852px | iPhone 15 Pro |
| iphone_15_pro_max | 430px | 932px | iPhone 15 Pro Max |
| pixel_7 | 412px | 915px | Google Pixel 7 |
| galaxy_s21 | 360px | 800px | Samsung Galaxy S21 |

## Configurazione

L'URL base si cambia con la variabile d'ambiente `BASE_URL` (predefinito `http://localhost:8000`).

Modifica `conftest.py` per:
- Aggiungere/rimuovere viewport
- Modificare timeout
