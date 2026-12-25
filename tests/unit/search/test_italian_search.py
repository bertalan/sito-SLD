"""Ricerca nel sito: singolare e plurale trovano le stesse pagine."""
from unittest import skipUnless

from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from wagtail.images import get_image_model
from wagtail.search.backends import get_search_backend

from tests.factories import ArticlePageFactory, ImageFactory, ServicePageFactory


@skipUnless(connection.vendor == 'postgresql', 'Lo stemming italiano è di PostgreSQL')
class ItalianSearchTest(TestCase):

    def search(self, query):
        response = self.client.get('/search/', {'query': query})
        return [page.title for page in response.context['search_results']]

    def test_plural_finds_the_singular_and_vice_versa(self):
        ArticlePageFactory(title='Lo sfratto per morosità')
        ServicePageFactory(title='Locazioni', body='<p>Assistenza nei contratti.</p>')
        ArticlePageFactory(title='Guida in stato di ebbrezza')

        self.assertEqual(self.search('sfratti'), ['Lo sfratto per morosità'])
        self.assertEqual(self.search('locazione'), ['Locazioni'])
        self.assertEqual(self.search('contratto'), ['Locazioni'])

    def test_update_index_rebuilds_the_same_results(self):
        ArticlePageFactory(title='Lo sfratto per morosità')
        get_search_backend().reset_indexes()
        self.assertEqual(self.search('sfratti'), [])

        call_command('update_index', verbosity=0)

        self.assertEqual(self.search('sfratti'), ['Lo sfratto per morosità'])

    def test_numbers_after_a_hyphen(self):
        titles = {
            'covid-19': 'Indennizzi covid-19',
            '28-2010': 'Mediazione, legge 28-2010',
            'legge-104': 'Permessi legge-104',
            'indennizzo covid-19': 'Indennizzi covid-19',
            '231/2001': 'Codice 231/2001',
            'vice-presidente': 'Il vice-presidente della società',
        }
        for title in dict.fromkeys(titles.values()):
            ArticlePageFactory(title=title)

        for query, title in titles.items():
            with self.subTest(query=query):
                self.assertEqual(self.search(query), [title])
        self.assertEqual(self.search('covid-20'), [])
        self.assertEqual(self.search('sfratto covid-19'), [])

    def test_image_title_typed_whole(self):
        """Nell'admin si cerca mentre si scrive, quindi valgono anche i titoli a metà."""
        titles = ('IMG-20231201-WA0001', 'scansione-2024-12.jpg')
        for title in titles:
            with self.captureOnCommitCallbacks(execute=True):
                ImageFactory(title=title)

        for query, title in ((titles[0], titles[0]), ('IMG-2023', titles[0]), (titles[1], titles[1])):
            with self.subTest(query=query):
                found = get_search_backend().autocomplete(query, get_image_model())
                self.assertEqual([image.title for image in found], [title])
