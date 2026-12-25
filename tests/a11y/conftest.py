"""
Strumenti per i controlli di accessibilità con axe-core in un browser vero.

axe-core 4.14.1 (Deque Systems, licenza MPL-2.0) è incluso in questa cartella
senza modifiche: i test non lo scaricano. La licenza è in testa al file.
"""
import pytest
from django.core.cache import cache
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from sld_project.models import SiteSettings
from sld_project.tests import setup_wagtail_home
from tests.factories import AvailabilityRuleFactory

TESTO = (
    '<h2>Come funziona</h2><p>Per i recapiti si veda '
    '<a href="/contatti/">la pagina dei contatti</a> dello studio.</p>'
)


def _avvia_browser(playwright):
    """Chromium di Playwright o, se manca, il Chrome di sistema."""
    for opzioni in ({}, {'channel': 'chrome'}):
        try:
            return playwright.chromium.launch(headless=True, **opzioni)
        except PlaywrightError:
            continue
    pytest.skip('Nessun browser: mancano il Chromium di Playwright e Chrome')


@pytest.fixture(scope='session')
def contesto():
    """Un solo contesto per processo: Tailwind e i font si scaricano una volta."""
    # Playwright tiene un ciclo asincrono nel thread dei test: senza questa
    # variabile Django rifiuterebbe lì ogni accesso al database
    with pytest.MonkeyPatch.context() as ambiente, sync_playwright() as playwright:
        ambiente.setenv('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')
        browser = _avvia_browser(playwright)
        contesto = browser.new_context(locale='it-IT')
        # Le immagini della mappa non servono ai controlli
        contesto.route('**/*.tile.openstreetmap.org/**', lambda route: route.abort())
        yield contesto
        browser.close()


@pytest.fixture
def pagina(contesto):
    """Scheda di un visitatore nuovo, senza consenso ai cookie."""
    contesto.clear_cookies()
    scheda = contesto.new_page()
    # Senza un ascoltatore già attivo la finestra di scelta dei file può aprirsi prima che
    # Playwright la intercetti, e il test resta ad aspettarla
    scheda.on('filechooser', lambda scelta: None)
    yield scheda
    # Le scelte del pannello Accessibilità restano nel browser: non passano al test dopo
    if scheda.url.startswith('http'):
        scheda.evaluate('localStorage.clear()')
    scheda.close()


@pytest.fixture
def sito(live_server):
    """Indirizzo del sito acceso, con una pagina per ogni tipo."""
    from articles.models import ArticleCategory, ArticleIndexPage, ArticlePage
    from contact.models import ContactPage
    from domiciliazioni.models import DomiciliazioniPage
    from services.models import ServiceArea, ServicePage, ServicesIndexPage

    # Il middleware avvierebbe la sincronizzazione di Google Calendar
    cache.set('google_calendar_sync_in_progress', True)

    home = setup_wagtail_home()
    home.about_text = TESTO
    home.save()

    studio = SiteSettings.get_current()
    studio.studio_name = 'Studio Legale Prova'
    studio.lawyer_name = 'Avv. Prova'
    studio.city = 'Lecce'
    studio.phone = '+39 0832 000000'
    studio.email = 'studio@example.com'
    studio.maps_lat, studio.maps_lng = '40.35333', '18.17833'
    studio.facebook_url = studio.x_url = studio.linkedin_url = 'https://social.example.com/'
    studio.privacy_policy = TESTO
    studio.save()

    area = ServiceArea.objects.create(
        name='Diritto di famiglia', slug='famiglia', icon='users',
        short_description='Separazioni, divorzi e successioni.',
    )
    aree = home.add_child(instance=ServicesIndexPage(
        title='Aree di Attività', slug='aree-attivita', intro=TESTO))
    aree.add_child(instance=ServicePage(
        title='Diritto di famiglia', slug='famiglia', service_area=area,
        subtitle='Separazioni e divorzi', body=TESTO))

    guide = ArticleCategory.objects.create(name='Guide', slug='guide')
    articoli = home.add_child(instance=ArticleIndexPage(
        title='Articoli', slug='articoli', intro=TESTO))
    for titolo, slug in (('Guida al divorzio', 'guida'), ('Affidamento dei figli', 'figli')):
        articolo = articoli.add_child(instance=ArticlePage(
            title=titolo, slug=slug, subtitle='Cosa sapere', body=TESTO, category=guide))
        articolo.service_areas.add(area)
        articolo.save_revision().publish()

    home.add_child(instance=ContactPage(title='Contatti', slug='contatti', intro=TESTO))
    home.add_child(instance=DomiciliazioniPage(
        title='Domiciliazioni', slug='domiciliazioni', intro=TESTO, service_description=TESTO))

    for giorno in range(5):
        AvailabilityRuleFactory(weekday=giorno)
    return live_server.url
