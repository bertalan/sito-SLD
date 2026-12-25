"""
Test TDD per verificare che tutti i link del sito funzionino.
"""
from django.test import TestCase, Client
from django.urls import reverse
from wagtail.models import Page, Site


def setup_wagtail_home():
    """Helper per creare la HomePage se non esiste.
    
    Wagtail crea una pagina di benvenuto con slug='home' nella migrazione 0002_initial_data.
    Dobbiamo sostituirla con la nostra HomePage.
    """
    from home.models import HomePage
    
    # Se la nostra HomePage esiste già, restituiscila
    if HomePage.objects.filter(slug='home').exists():
        return HomePage.objects.get(slug='home')
    
    # Ottieni la pagina root
    root = Page.objects.get(slug='root')
    
    # Cerca la pagina di benvenuto di Wagtail (ha slug='home' ma non è HomePage)
    try:
        welcome_page = Page.objects.get(slug='home', depth=2)
        # Verifica se è già una HomePage
        if hasattr(welcome_page, 'homepage'):
            return welcome_page.specific
        # Elimina la welcome page
        welcome_page.delete()
    except Page.DoesNotExist:
        pass
    
    # Ripara l'albero Wagtail dopo la cancellazione
    Page.fix_tree()
    
    # Ricarica root dopo fix_tree
    root = Page.objects.get(slug='root')
    
    # Crea la nostra HomePage usando add_child (metodo corretto)
    home = HomePage(title="Home", slug="home")
    root.add_child(instance=home)
    
    # Aggiorna o crea il site
    site = Site.objects.first()
    if site:
        site.root_page = home
        site.save()
    else:
        Site.objects.create(
            hostname='localhost',
            port=80,
            root_page=home,
            is_default_site=True
        )
    
    return home


class NavigationLinksTest(TestCase):
    """Test per verificare che tutti i link di navigazione funzionino."""
    
    def setUp(self):
        self.client = Client()
        setup_wagtail_home()
    
    def test_homepage_loads(self):
        """Verifica che la homepage si carichi."""
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
    
    def test_booking_page_loads(self):
        """Verifica che la pagina prenotazione si carichi (non 500)."""
        response = self.client.get('/prenota/')
        # Deve essere 200 o al massimo 404 se non configurato, ma MAI 500
        self.assertIn(response.status_code, [200, 302])
    
    def test_booking_slots_api(self):
        """Verifica che l'API slots funzioni."""
        from datetime import date, timedelta
        from booking.models import AvailabilityRule
        from datetime import time
        
        # Creo una regola per Lunedì
        AvailabilityRule.objects.create(
            name="Test", weekday=0, start_time=time(9, 0), end_time=time(13, 0), is_active=True
        )
        
        # Trova il prossimo Lunedì
        today = date.today()
        days_until_monday = (7 - today.weekday()) % 7 or 7
        next_monday = today + timedelta(days=days_until_monday)
        
        response = self.client.get(f'/prenota/slots/{next_monday.isoformat()}/')
        self.assertEqual(response.status_code, 200)
    
    def test_admin_redirects_to_login(self):
        """Verifica che l'admin reindirizzi al login."""
        response = self.client.get('/admin/')
        # Deve reindirizzare al login (302) o mostrare il login (200)
        self.assertIn(response.status_code, [200, 302])


class WagtailPagesTest(TestCase):
    """Test per verificare le pagine Wagtail."""
    
    def setUp(self):
        self.client = Client()
        self.home = setup_wagtail_home()
    
    def test_services_page_accessible(self):
        """Verifica che la pagina servizi sia accessibile dopo la creazione."""
        from services.models import ServicesIndexPage
        
        # Creo la pagina servizi
        services_page = ServicesIndexPage(
            title="Aree di Attività",
            slug="aree-attivita"
        )
        self.home.add_child(instance=services_page)
        
        response = self.client.get('/aree-attivita/')
        self.assertEqual(response.status_code, 200)
    
    def test_contact_page_accessible(self):
        """Verifica che la pagina contatti sia accessibile dopo la creazione."""
        from contact.models import ContactPage
        
        contact_page = ContactPage(
            title="Contatti",
            slug="contatti",
            intro="Contattaci",
        )
        self.home.add_child(instance=contact_page)
        
        response = self.client.get('/contatti/')
        self.assertEqual(response.status_code, 200)
    
    def test_domiciliazioni_page_accessible(self):
        """Verifica che la pagina domiciliazioni sia accessibile dopo la creazione."""
        from domiciliazioni.models import DomiciliazioniPage
        
        domiciliazioni_page = DomiciliazioniPage(
            title="Domiciliazioni",
            slug="domiciliazioni",
            intro="Richiedi una domiciliazione"
        )
        self.home.add_child(instance=domiciliazioni_page)
        
        response = self.client.get('/domiciliazioni/')
        self.assertEqual(response.status_code, 200)


class SitemapTest(TestCase):
    """Test per la sitemap XML."""
    
    def setUp(self):
        self.client = Client()
    
    def test_sitemap_returns_xml(self):
        """Verifica che la sitemap restituisca XML valido."""
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response.status_code, 200)
        # Wagtail usa application/xml
        self.assertIn('xml', response['Content-Type'])
    
    def test_sitemap_contains_urls(self):
        """Verifica che la sitemap contenga URL."""
        response = self.client.get('/sitemap.xml')
        content = response.content.decode('utf-8')
        self.assertIn('<?xml', content)
        self.assertIn('<urlset', content)
        self.assertIn('<url>', content)
        self.assertIn('<loc>', content)


class RobotsTxtTest(TestCase):
    """Test per robots.txt."""
    
    def setUp(self):
        self.client = Client()
    
    def test_robots_txt_accessible(self):
        """Verifica che robots.txt sia accessibile."""
        response = self.client.get('/robots.txt')
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/plain', response['Content-Type'])
    
    def test_robots_txt_content(self):
        """Verifica il contenuto di robots.txt."""
        response = self.client.get('/robots.txt')
        content = response.content.decode('utf-8')
        
        # Deve contenere le direttive base
        self.assertIn('User-agent:', content)
        self.assertIn('Allow:', content)
        self.assertIn('Sitemap:', content)
        
        # Deve bloccare admin
        self.assertIn('/admin/', content)


class CookieBannerTest(TestCase):
    """Test per il cookie banner GDPR."""
    
    def setUp(self):
        self.client = Client()
        setup_wagtail_home()
    
    def test_cookie_banner_present_in_html(self):
        """Verifica che il cookie banner sia presente nell'HTML."""
        response = self.client.get('/')
        content = response.content.decode('utf-8')
        
        # Deve contenere il div del cookie banner
        self.assertIn('cookie-banner', content)
        self.assertIn('Accetta', content)
    
    def test_cookie_banner_has_privacy_link(self):
        """Verifica che il banner abbia link alla privacy policy."""
        response = self.client.get('/')
        content = response.content.decode('utf-8')
        
        self.assertIn('/privacy/', content)


class GoogleAnalyticsTest(TestCase):
    """Test per Google Analytics."""
    
    def setUp(self):
        self.client = Client()
        setup_wagtail_home()
    
    def test_ga_script_present_when_configured(self):
        """Verifica che lo script GA sia presente quando configurato."""
        from django.test import override_settings
        
        with override_settings(GA4_MEASUREMENT_ID='G-TEST123'):
            response = self.client.get('/')
            content = response.content.decode('utf-8')
            
            # Lo script GA deve essere presente nel template
            self.assertIn('gtag', content)
            self.assertIn('G-TEST123', content)
    
    def test_ga_conditional_loading(self):
        """Verifica che GA sia condizionato dal consenso cookie."""
        response = self.client.get('/')
        content = response.content.decode('utf-8')
        
        # Deve esserci la logica di verifica del consenso nel cookie banner
        self.assertIn('cookie_consent', content)
    
    def test_ga_not_loaded_without_config(self):
        """Verifica che GA non sia caricato senza configurazione."""
        response = self.client.get('/')
        content = response.content.decode('utf-8')
        
        # Senza GA4_MEASUREMENT_ID, non deve esserci gtag
        self.assertNotIn('googletagmanager.com/gtag', content)

class MatomoTest(TestCase):
    """Test per Matomo Analytics."""
    
    def setUp(self):
        self.client = Client()
        setup_wagtail_home()
    
    def test_matomo_script_present_when_configured(self):
        """Verifica che lo script Matomo sia presente quando configurato."""
        from django.test import override_settings
        
        with override_settings(MATOMO_URL='https://matomo.example.com', MATOMO_SITE_ID='5'):
            response = self.client.get('/')
            content = response.content.decode('utf-8')
            
            # Lo script Matomo deve essere presente
            self.assertIn('_paq', content)
            self.assertIn('matomo.example.com', content)
            self.assertIn('5', content)
    
    def test_matomo_not_loaded_without_config(self):
        """Verifica che Matomo non sia caricato senza configurazione."""
        response = self.client.get('/')
        content = response.content.decode('utf-8')
        
        # Senza MATOMO_URL, non deve esserci _paq push per trackPageView
        # (potrebbe esserci l'array _paq vuoto ma non il tracking)
        self.assertNotIn('trackPageView', content)
    
    def test_both_analytics_can_coexist(self):
        """Verifica che GA4 e Matomo possano coesistere."""
        from django.test import override_settings
        
        with override_settings(
            GA4_MEASUREMENT_ID='G-TEST123',
            MATOMO_URL='https://matomo.example.com',
            MATOMO_SITE_ID='5'
        ):
            response = self.client.get('/')
            content = response.content.decode('utf-8')
            
            # Entrambi devono essere presenti
            self.assertIn('gtag', content)
            self.assertIn('G-TEST123', content)
            self.assertIn('_paq', content)
            self.assertIn('matomo.example.com', content)

    def test_matomo_tracker_order_correct(self):
        """
        Verifica che l'ordine delle operazioni Matomo sia corretto:
        setDoNotTrack e config PRIMA di trackPageView.
        """
        from django.test import override_settings
        
        with override_settings(MATOMO_URL='https://piwik.gpsbooking.com', MATOMO_SITE_ID='7'):
            response = self.client.get('/')
            content = response.content.decode('utf-8')
            
            # setDoNotTrack deve essere presente
            self.assertIn('setDoNotTrack', content)
            
            # Trova le posizioni relative
            set_tracker_pos = content.find("setTrackerUrl")
            set_site_id_pos = content.find("setSiteId")
            track_pageview_pos = content.find("trackPageView")
            
            # setTrackerUrl e setSiteId devono venire PRIMA di trackPageView
            self.assertLess(set_tracker_pos, track_pageview_pos, 
                "setTrackerUrl deve essere prima di trackPageView")
            self.assertLess(set_site_id_pos, track_pageview_pos,
                "setSiteId deve essere prima di trackPageView")
    
    def test_matomo_noscript_fallback_present(self):
        """Verifica che il fallback noscript per Matomo sia presente."""
        from django.test import override_settings
        
        with override_settings(MATOMO_URL='https://piwik.gpsbooking.com', MATOMO_SITE_ID='7'):
            response = self.client.get('/')
            content = response.content.decode('utf-8')
            
            # Deve esserci il fallback noscript con img tracker
            self.assertIn('<noscript>', content)
            self.assertIn('matomo.php?idsite=7', content)


class PrivacyConsentFormTest(TestCase):
    """Test per verificare il checkbox consenso privacy nei form."""
    
    def setUp(self):
        self.client = Client()
        
        from domiciliazioni.models import DomiciliazioniPage
        
        self.home = setup_wagtail_home()
        
        # Crea pagina domiciliazioni
        if not DomiciliazioniPage.objects.filter(slug='domiciliazioni').exists():
            dom = DomiciliazioniPage(title="Domiciliazioni", slug="domiciliazioni")
            self.home.add_child(instance=dom)
    
    def test_booking_page_has_privacy_consent_checkbox(self):
        """Verifica che la pagina prenotazione abbia il checkbox privacy."""
        response = self.client.get('/prenota/')
        # La pagina deve essere accessibile
        self.assertIn(response.status_code, [200, 302])
        
        if response.status_code == 200:
            content = response.content.decode('utf-8')
            # Deve contenere il checkbox privacy_consent required
            self.assertIn('name="privacy_consent"', content)
            self.assertIn('required', content)
            self.assertIn('/privacy/', content)
            self.assertIn('GDPR', content)
    
    def test_domiciliazioni_page_has_privacy_consent_checkbox(self):
        """Verifica che la pagina domiciliazioni abbia il checkbox privacy."""
        response = self.client.get('/domiciliazioni/')
        self.assertEqual(response.status_code, 200)
        
        content = response.content.decode('utf-8')
        
        # Deve contenere il checkbox privacy_consent required
        self.assertIn('name="privacy_consent"', content)
        self.assertIn('required', content)
        self.assertIn('/privacy/', content)
        self.assertIn('GDPR', content)


class LegacyRedirectTest(TestCase):
    """Test per i redirect intelligenti dalle vecchie URL /it/*."""
    
    def setUp(self):
        self.client = Client()
    
    def test_news_url_extracts_keywords(self):
        """Verifica che le URL /it/News/... estraggano keyword dal titolo."""
        response = self.client.get('/it/News/non-e-piu-necessaria-l-elezione-di-domicilio-da-parte-dell-avvocato.html')
        
        # Deve essere un redirect 302 (non permanente per non cacheare)
        self.assertEqual(response.status_code, 302)
        
        # Deve puntare alla ricerca con keyword
        redirect_url = response.url
        self.assertIn('/search/', redirect_url)
        self.assertIn('query=', redirect_url)
        # Deve contenere parole significative
        self.assertIn('elezione', redirect_url.lower())
    
    def test_search_url_with_searchword(self):
        """Verifica che le URL con ?searchword= estraggano dalla query string."""
        response = self.client.get('/it/Ricerca.html?searchword=famiglia//')
        
        self.assertEqual(response.status_code, 302)
        redirect_url = response.url
        self.assertIn('/search/', redirect_url)
        self.assertIn('famiglia', redirect_url.lower())
    
    def test_tag_url_extracts_tag_name(self):
        """Verifica che le URL /it/tag/... estraggano il nome del tag."""
        response = self.client.get('/it/tag/multa.html')
        
        self.assertEqual(response.status_code, 302)
        redirect_url = response.url
        self.assertIn('/search/', redirect_url)
        self.assertIn('multa', redirect_url.lower())
    
    def test_fallback_to_articles(self):
        """Verifica che URL senza keyword vadano alla pagina articoli."""
        response = self.client.get('/it/')
        
        # Deve essere un redirect 301 (permanente) alla pagina articoli
        self.assertEqual(response.status_code, 301)
        self.assertIn('articoli', response.url.lower())
    
    def test_short_keywords_fallback(self):
        """Verifica che keyword troppo corte vadano alla pagina articoli."""
        response = self.client.get('/it/tag/a.html')
        
        # "a" è troppo corta, deve fare fallback
        self.assertEqual(response.status_code, 301)
        self.assertIn('articoli', response.url.lower())
    
    def test_url_with_special_characters(self):
        """Verifica che caratteri speciali siano gestiti correttamente."""
        response = self.client.get('/it/News/sentenza-n-123-2025.html')
        
        self.assertEqual(response.status_code, 302)
        redirect_url = response.url
        self.assertIn('/search/', redirect_url)
        self.assertIn('sentenza', redirect_url.lower())
    
    def test_searchphrase_parameter(self):
        """Verifica che anche searchphrase funzioni come searchword."""
        response = self.client.get('/it/Ricerca.html?searchphrase=divorzio')
        
        self.assertEqual(response.status_code, 302)
        redirect_url = response.url
        self.assertIn('/search/', redirect_url)
        self.assertIn('divorzio', redirect_url.lower())
    
    def test_stopwords_filtered(self):
        """Verifica che le stopwords italiane siano filtrate."""
        from sld_project.views import _extract_keywords_from_slug
        
        # "il", "della", "e" sono stopwords
        result = _extract_keywords_from_slug('il-diritto-della-famiglia-e-minori')
        
        # Deve contenere solo parole significative
        self.assertIn('diritto', result)
        self.assertIn('famiglia', result)
        self.assertIn('minori', result)
        # Non deve contenere stopwords
        self.assertNotIn(' il ', f' {result} ')
        self.assertNotIn(' e ', f' {result} ')
        self.assertNotIn('della', result)