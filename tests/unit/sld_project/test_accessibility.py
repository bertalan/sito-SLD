"""
Accessibilità delle pagine pubbliche, per la parte che si controlla senza browser.
Contrasto e regole WCAG sulle pagine complete: tests/a11y.
"""
from collections import Counter

from bs4 import BeautifulSoup
from django.test import TestCase

from articles.models import ArticleIndexPage
from domiciliazioni.models import DomiciliazioniPage
from sld_project.tests import setup_wagtail_home

CONTROLS = 'input:not([type=hidden]), select, textarea'


class ConformityClaimTest(TestCase):

    def test_site_does_not_claim_to_be_conformant(self):
        """Dichiararsi conformi a una norma senza esserlo inganna i visitatori."""
        response = self.client.get('/privacy/')

        self.assertContains(response, 'id="a11y-panel"')
        self.assertNotRegex(response.content.decode(), r'(?i)wcag|legge stanca|conform[ei]')


class FormFieldsTest(TestCase):
    """I moduli pubblici: ogni campo dice a cosa serve anche a chi non lo vede."""

    PAGES = ('/prenota/', '/domiciliazioni/', '/search/', '/articoli/')

    @classmethod
    def setUpTestData(cls):
        home = setup_wagtail_home()
        home.add_child(instance=DomiciliazioniPage(title='Domiciliazioni', slug='domiciliazioni'))
        home.add_child(instance=ArticleIndexPage(title='Articoli', slug='articoli'))

    def page(self, url):
        return BeautifulSoup(self.client.get(url).content, 'html.parser')

    def test_every_field_has_a_label(self):
        """Il segnaposto non basta: sparisce appena si scrive."""
        for url in self.PAGES:
            with self.subTest(url=url):
                main = self.page(url).main
                controls = main.select(CONTROLS)
                self.assertTrue(controls)
                labelled = {label['for'] for label in main.select('label[for]')}
                ids = {tag['id'] for tag in main.select('[id]')}
                missing = [c['name'] for c in controls
                           if c.get('id') not in labelled and not c.find_parent('label')
                           and c.get('aria-labelledby') not in ids]
                self.assertEqual(missing, [])

    def test_every_label_belongs_to_something(self):
        for url in self.PAGES:
            with self.subTest(url=url):
                main = self.page(url).main
                targets = {c['id'] for c in main.select(CONTROLS) if c.get('id')}
                groups = {g['aria-labelledby'] for g in main.select('[role=radiogroup]')}
                orphans = [label.get_text(' ', strip=True) for label in main.select('label')
                           if label.get('for') not in targets and label.get('id') not in groups
                           and not label.select(CONTROLS)]
                self.assertEqual(orphans, [])

    def test_ids_are_unique(self):
        for url in self.PAGES:
            with self.subTest(url=url):
                ids = Counter(tag['id'] for tag in self.page(url).select('[id]'))
                self.assertEqual([i for i, count in ids.items() if count > 1], [])

    def test_personal_data_can_be_filled_by_the_browser(self):
        """WCAG 1.3.5: solo i dati di chi scrive, con i nomi previsti dalla norma."""
        expected = {
            '/prenota/': {
                'first_name': 'given-name', 'last_name': 'family-name',
                'email': 'email', 'phone': 'tel',
                'invoice_name': 'billing name', 'invoice_address': 'billing address-line1',
                'invoice_zip': 'billing postal-code', 'invoice_city': 'billing address-level2',
                'invoice_province': 'billing address-level1',
                'invoice_country': 'billing country-name',
            },
            '/domiciliazioni/': {
                'nome_avvocato': 'name', 'email': 'email', 'telefono': 'tel',
                'website_url': 'off',  # trappola per i bot
            },
        }
        for url, fields in expected.items():
            with self.subTest(url=url):
                found = {c['name']: c['autocomplete']
                         for c in self.page(url).main.select('[autocomplete]')}
                self.assertEqual(found, fields)

    def test_month_buttons_have_a_name(self):
        """Li disegna renderCalendar: contengono solo una freccia."""
        response = self.client.get('/prenota/')

        self.assertContains(response, 'aria-label="Mese precedente"')
        self.assertContains(response, 'aria-label="Mese successivo"')
