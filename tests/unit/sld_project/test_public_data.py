"""
Le pagine pubbliche mostrano solo dati veri: un campo vuoto in Impostazioni
Studio si omette, non si sostituisce con un segnaposto.
"""
import json
import tempfile
from importlib import import_module
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.test import TestCase, override_settings
from django.utils import timezone
from wagtail.images.models import Image
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Site

from articles.models import ArticleIndexPage, ArticlePage
from contact.models import ContactPage
from sld_project.models import SiteSettings
from sld_project.tests import setup_wagtail_home

PLACEHOLDERS = ('Mario Rossi', 'Via Roma', 'Roma', 'Lazio', '12345678', 'example.')


class PublicDataTest(TestCase):

    def setUp(self):
        home = setup_wagtail_home()
        home.add_child(instance=ContactPage(title='Contatti', slug='contatti'))
        self.studio = SiteSettings.for_site(Site.objects.get(is_default_site=True))

    def fill(self, **fields):
        for name, value in fields.items():
            setattr(self.studio, name, value)
        self.studio.save()

    def test_empty_settings_show_no_placeholder(self):
        for url in ('/', '/contatti/'):
            response = self.client.get(url)
            for placeholder in PLACEHOLDERS:
                with self.subTest(url=url, placeholder=placeholder):
                    self.assertNotContains(response, placeholder)

    def test_filled_settings_are_shown(self):
        self.fill(lawyer_name='Avv. Anna Bianchi', phone='+39 0832 111111',
                  address='Piazza Mazzini 72', city='Lecce',
                  maps_lat='40.35333', maps_lng='18.17833')

        self.assertContains(self.client.get('/'), '<span>Avv. Anna Bianchi • Lecce</span>')
        response = self.client.get('/contatti/')
        for text in ('Piazza Mazzini 72', '+39 0832 111111', 'Studio di Lecce',
                     'lo studio di Lecce o in videochiamata', 'const studioLat = 40.35333;'):
            with self.subTest(text=text):
                self.assertContains(response, text)

    def test_contact_page_without_coordinates_has_no_map(self):
        """Con coordinate vuote lo script della mappa era JavaScript non valido."""
        response = self.client.get('/contatti/')

        self.assertNotContains(response, 'studioLat')
        self.assertNotContains(response, 'id="map"')
        self.assertNotContains(response, 'maps.apple.com')

    def test_article_without_a_lawyer_name_is_signed_by_the_studio(self):
        home = setup_wagtail_home()
        index = home.add_child(instance=ArticleIndexPage(title='Articoli', slug='articoli'))
        article = index.add_child(instance=ArticlePage(
            title='Guida', slug='guida', body='<p>Testo</p>'))

        response = self.client.get(article.url)

        self.assertContains(response, '<meta name="author" content="Studio Legale">')
        self.assertContains(response, '<meta property="article:author" content="Studio Legale">')
        # L'autore nei dati strutturati è controllato in articles/tests.py


class LogoTest(TestCase):
    """Il logo è solo quello caricato: se manca si omette, senza errori."""

    def setUp(self):
        home = setup_wagtail_home()
        home.add_child(instance=ContactPage(title='Contatti', slug='contatti'))
        self.studio = SiteSettings.for_site(Site.objects.get(is_default_site=True))

    def use_manifest_storage(self):
        """Storage statico del LIVE: un file assente dal manifest dà errore 500."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        source = Path(settings.BASE_DIR) / 'sld_project' / 'static'
        paths = [str(file.relative_to(source)) for file in source.rglob('*.*')]
        Path(root.name, 'staticfiles.json').write_text(json.dumps(
            {'version': '1.1', 'hash': '', 'paths': {path: path for path in paths}}))
        override = override_settings(STATIC_ROOT=root.name, STORAGES={
            **settings.STORAGES,
            'staticfiles': {
                'BACKEND': 'django.contrib.staticfiles.storage.ManifestStaticFilesStorage',
            },
        })
        override.enable()
        self.addCleanup(override.disable)

    def test_pages_work_without_a_logo(self):
        self.use_manifest_storage()

        for url, status in (('/', 200), ('/contatti/', 200), ('/non-esiste/', 404)):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, status)
                self.assertNotIn('StudioLegale.svg', response.content.decode())
                for tag in ('og:image', 'twitter:image', '"logo"', '"image"'):
                    self.assertNotIn(tag, response.content.decode())

    def test_uploaded_logo_is_used_everywhere(self):
        self.studio.logo = Image.objects.create(
            title='Logo', file=get_test_image_file('logo.png'))
        self.studio.save()
        url = self.studio.logo.file.url

        response = self.client.get('/')

        # Menu, menu mobile e intestazione della home
        self.assertContains(response, f'<img src="{url}"', count=3)
        absolute = f'http://testserver{url}'
        self.assertContains(response, f'<meta property="og:image" content="{absolute}" />')
        self.assertContains(response, f'<meta name="twitter:image" content="{absolute}" />')
        self.assertContains(response, f'"logo": "{absolute}"')


class LawyerNamePlaceholderMigrationTest(TestCase):
    """La migrazione 0018 svuota il nome segnaposto già salvato nel database."""

    def migrated_name(self, name):
        studio = SiteSettings.for_site(Site.objects.get(is_default_site=True))
        SiteSettings.objects.filter(pk=studio.pk).update(lawyer_name=name)
        migration = import_module('sld_project.migrations.0018_no_placeholder_defaults')
        migration.clear_placeholder_lawyer_name(apps, None)
        return SiteSettings.objects.get(pk=studio.pk).lawyer_name

    def test_placeholder_is_cleared(self):
        self.assertEqual(self.migrated_name('Avv. Mario Rossi'), '')

    def test_real_name_is_kept(self):
        self.assertEqual(self.migrated_name('Avv. Anna Bianchi'), 'Avv. Anna Bianchi')


class FooterYearTest(TestCase):

    def test_copyright_has_the_current_year(self):
        response = self.client.get('/pagina-inesistente/')

        self.assertContains(response, f'&copy; {timezone.localdate().year} ', status_code=404)
