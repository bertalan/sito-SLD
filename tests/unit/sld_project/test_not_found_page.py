"""Pagina 404: i link proposti portano a pagine che esistono."""
import datetime

from django.test import TestCase

from articles.models import ArticleIndexPage, ArticlePage
from sld_project.tests import setup_wagtail_home


class NotFoundPageTest(TestCase):

    def test_all_articles_link(self):
        index = setup_wagtail_home().add_child(
            instance=ArticleIndexPage(title='Articoli', slug='articoli-e-approfondimenti'))
        index.add_child(instance=ArticlePage(
            title='Guida', slug='guida', body='<p>Testo</p>', first_published_at=datetime.datetime.now(datetime.UTC)))

        response = self.client.get('/pagina-inesistente/')

        self.assertContains(response, 'href="/articoli-e-approfondimenti/"', status_code=404)
        self.assertNotContains(response, 'href="/articoli/"', status_code=404)
