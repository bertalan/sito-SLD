"""
Domiciliazioni, aree di attività, categorie e link social: si creano e si modificano dal pannello.
"""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from articles.models import ArticleCategory
from contact.models import SocialLink
from domiciliazioni.models import DomiciliazioniSubmission
from services.models import ServiceArea
from sld_project.tests import setup_wagtail_home
from tests.factories import (
    PDF_BYTES,
    DomiciliazioniDocumentFactory,
    DomiciliazioniSubmissionFactory,
    ServiceAreaFactory,
)
from tests.panel import PanelMixin

SUBMISSION = 'wagtailsnippets_domiciliazioni_domiciliazionisubmission'


class DomiciliazioniFormTest(PanelMixin, TestCase):

    def edit(self, submission):
        return self.open(reverse(f'{SUBMISSION}:edit', args=[submission.pk]))

    def test_create(self):
        page = self.fill(
            self.open(reverse(f'{SUBMISSION}:add')), 'nome_avvocato', nome_avvocato='Avv. Carla Neri',
            email='neri@example.com', tribunale='tar', numero_rg='77/2098', data_udienza='2098-01-06')

        submission = DomiciliazioniSubmission.objects.get()
        self.assertEqual(page.rows(f'{SUBMISSION}:edit'), [submission.pk])
        self.assertEqual((submission.nome_avvocato, submission.tribunale, str(submission.data_udienza),
                          submission.status), ('Avv. Carla Neri', 'tar', '2098-01-06', 'pending'))

    def test_outcome_is_recorded(self):
        submission = DomiciliazioniSubmissionFactory()
        DomiciliazioniDocumentFactory(submission=submission)

        self.fill(self.edit(submission), 'nome_avvocato', status='completed', esito_udienza='Rinvio al 3 marzo')

        saved = DomiciliazioniSubmission.objects.get()
        self.assertEqual((saved.status, saved.esito_udienza, saved.numero_rg, saved.documents.count()),
                         ('completed', 'Rinvio al 3 marzo', submission.numero_rg, 1))

    def test_document_added_and_downloaded(self):
        submission = DomiciliazioniSubmissionFactory()

        self.fill(self.edit(submission), 'nome_avvocato', **{
            'documents-TOTAL_FORMS': '1', 'documents-0-id': '',
            'documents-0-file': SimpleUploadedFile('atto.pdf', PDF_BYTES, 'application/pdf')})

        file = submission.documents.get().file
        self.assertIn(file.url, [href for _, href in self.edit(submission).links])
        self.assertEqual(b''.join(self.client.get(file.url).streaming_content), PDF_BYTES)


class SiteTablesTest(PanelMixin, TestCase):

    def add(self, table, **fields):
        return self.fill(self.open(reverse(f'wagtailsnippets_{table}:add')), next(iter(fields)), **fields)

    def edit(self, table, obj, **fields):
        url = reverse(f'wagtailsnippets_{table}:edit', args=[obj.pk])
        return self.fill(self.open(url), next(iter(fields)), **fields)

    def test_service_area_shows_on_the_home_page(self):
        setup_wagtail_home()

        self.add('services_servicearea', name='Diritto tributario', slug='tributario', icon='scale',
                 short_description='Cartelle e ricorsi.')
        self.assertContains(self.client.get('/'), 'Diritto tributario')

        self.edit('services_servicearea', ServiceArea.objects.get(), name='Diritto doganale')
        self.assertContains(self.client.get('/'), 'Diritto doganale')
        self.assertNotContains(self.client.get('/'), 'Diritto tributario')

    def test_article_category(self):
        page = self.add('articles_articlecategory', name='Pareri', slug='pareri')
        self.assertIn('Pareri', page.text)

        self.edit('articles_articlecategory', ArticleCategory.objects.get(), name='Pareri legali')
        category = ArticleCategory.objects.get()
        self.assertEqual((category.name, category.slug, category.icon), ('Pareri legali', 'pareri', 'file-text'))

    def test_social_link(self):
        self.add('contact_sociallink', platform='linkedin', url='https://social.example.com/')
        link = SocialLink.objects.get()
        self.assertEqual((link.platform, link.is_active), ('linkedin', True))

        self.edit('contact_sociallink', link, url='https://social.example.com/studio')
        self.assertEqual(SocialLink.objects.get().url, 'https://social.example.com/studio')

    def test_deletion_asks_first(self):
        area = ServiceAreaFactory(name='Vecchia area')
        url = reverse('wagtailsnippets_services_servicearea:delete', args=[area.pk])

        self.assertIn('Vecchia area', self.open(url).text)
        self.assertTrue(ServiceArea.objects.exists())

        self.read(self.client.post(url, follow=True))
        self.assertFalse(ServiceArea.objects.exists())
