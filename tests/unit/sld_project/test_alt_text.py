"""Le immagini del sito si descrivono con quello che lo studio ha scritto, o tacciono."""
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from articles.models import ArticleIndexPage, ArticlePage
from services.models import ServicesIndexPage
from sld_project.tests import setup_wagtail_home
from tests.factories import ImageFactory, SiteSettingsFactory

DESCRIPTION = 'La facciata del tribunale di Lecce'


class AltTextTest(TestCase):

    def setUp(self):
        self.home = setup_wagtail_home()
        self.index = self.home.add_child(instance=ArticleIndexPage(title='Articoli', slug='articoli'))

    def article(self, description):
        # La ricerca indicizza la pagina alla fine della transazione
        with self.captureOnCommitCallbacks(execute=True):
            page = self.index.add_child(instance=ArticlePage(
                title='Guida al divorzio', slug='guida', body='<p>Testo</p>',
                cover_image=ImageFactory(description=description)))
            page.save_revision().publish()
        return page

    def images(self, url):
        return BeautifulSoup(self.client.get(url).content, 'html.parser').main.select('img')

    def test_cover_with_a_description(self):
        page = self.article(DESCRIPTION)

        for url in (page.url, self.index.url, '/search/?query=divorzio'):
            with self.subTest(url=url):
                [image] = self.images(url)
                self.assertEqual(image['alt'], DESCRIPTION)

    def test_cover_without_a_description(self):
        """Accanto c'è già il titolo dell'articolo: ripeterlo, o leggere il nome del file, è solo rumore."""
        self.article('')

        for url in (self.index.url, '/search/?query=divorzio'):
            with self.subTest(url=url):
                [image] = self.images(url)
                self.assertEqual(image['alt'], '')

    def test_logo_says_the_studio_name_once(self):
        SiteSettingsFactory(studio_name='Studio Prova', logo=ImageFactory())

        page = BeautifulSoup(self.client.get('/').content, 'html.parser')

        self.assertEqual(page.select_one('#nav a[href="/"]')['aria-label'], 'Studio Prova, pagina iniziale')
        # In grande dietro il titolo è solo uno sfondo
        [watermark] = page.main.select('img')
        self.assertEqual(watermark['alt'], '')


class WritingAdviceTest(TestCase):

    def test_editor_explains_how_to_write_for_everyone(self):
        home = setup_wagtail_home()
        articles = home.add_child(instance=ArticleIndexPage(title='Articoli', slug='articoli'))
        areas = home.add_child(instance=ServicesIndexPage(title='Aree', slug='aree'))
        self.client.force_login(get_user_model().objects.create_superuser('redazione', password='x'))

        for parent, name in ((articles, ('articles', 'articlepage')), (areas, ('services', 'servicepage'))):
            with self.subTest(name=name):
                response = self.client.get(reverse('wagtailadmin_pages:add', args=(*name, parent.pk)))
                self.assertContains(response, 'clicca qui')
                self.assertContains(response, 'testo alternativo')
