"""
Le pagine del sito nel pannello: ogni tipo si crea, si guarda in anteprima, si
salva in bozza e si pubblica.
"""
from django.test import TestCase
from django.urls import reverse
from wagtail.models import Site
from wagtail.test.utils.form_data import rich_text

from articles.models import ArticleIndexPage, ArticlePage
from contact.models import ContactPage
from domiciliazioni.models import DomiciliazioniPage
from home.models import HomePage
from services.models import ServicePage, ServicesIndexPage
from sld_project.tests import setup_wagtail_home
from tests.factories import ArticleCategoryFactory, ImageFactory, ServiceAreaFactory
from tests.panel import PanelMixin

TEXT = '<h2>Come funziona</h2><p>Lo studio <b>ascolta</b> e poi scrive.</p>'
PUBLISH = {'action-publish': 'action-publish'}


class PageTestMixin(PanelMixin):
    """Gli stessi passaggi per ogni tipo di pagina."""
    model = None
    fields = {}
    # Quello che legge il visitatore
    shown = ()

    def setUp(self):
        super().setUp()
        self.home = setup_wagtail_home()
        self.parent = self.make_parent()
        self.values = {'title': 'Pagina nuova', 'slug': 'pagina-nuova', **self.fields}

    def make_parent(self):
        return self.home

    def add_form(self):
        """Dalla scelta del tipo di pagina; se il tipo è uno solo, il pannello apre subito il modulo."""
        choice = self.open(reverse('wagtailadmin_pages:add_subpage', args=[self.parent.pk]))
        return self.open(choice.link(self.model._meta.verbose_name) or choice.url)

    def create(self, **values):
        self.fill(self.add_form(), 'title', **{**self.values, **values})
        return self.model.objects.get(slug='pagina-nuova')

    def edit(self, page, **values):
        form = self.open(reverse('wagtailadmin_pages:edit', args=[page.pk]))
        self.fill(form, 'title', **values)

    def visit(self, page):
        """La pagina come la vede un visitatore."""
        return self.client_class().get(page.get_url())

    def preview(self, form, url, **params):
        """Il pannello manda i dati del modulo e poi chiede la pagina."""
        _, data = form.form('title')
        self.assertEqual(self.client.post(url, {**data, **self.values}).status_code, 200)
        return self.client.get(url, params)

    def assert_shown(self, response):
        for text in self.shown:
            self.assertContains(response, text)

    def test_preview_before_saving(self):
        meta = self.model._meta
        url = reverse('wagtailadmin_pages:preview_on_add',
                      args=[meta.app_label, meta.model_name, self.parent.pk])

        self.assert_shown(self.preview(self.add_form(), url))

        self.assertFalse(self.model.objects.filter(slug='pagina-nuova').exists())

    def test_draft_is_not_public(self):
        page = self.create()

        self.assertFalse(page.live)
        self.assertEqual(self.visit(page).status_code, 404)

    def test_published_page_is_public(self):
        self.assert_shown(self.visit(self.create(**PUBLISH)))

    def test_changes_are_public_only_when_published(self):
        page = self.create(**PUBLISH)

        self.edit(page, title='Titolo cambiato')
        page.refresh_from_db()
        self.assertEqual(page.title, 'Pagina nuova')

        self.edit(page, **PUBLISH)
        page.refresh_from_db()
        self.assertEqual(page.title, 'Titolo cambiato')
        self.shown = [text.replace('Pagina nuova', 'Titolo cambiato') for text in self.shown]
        self.assert_shown(self.visit(page))


class HomePageTest(PageTestMixin, TestCase):
    model = HomePage
    fields = {
        'hero_line1': 'TUTELA LEGALE', 'about_title': 'CHI SIAMO', 'about_text': rich_text(TEXT),
        'cta_title': 'PARLIAMONE', 'cta_button_text': 'Chiedi un appuntamento',
    }
    shown = ('TUTELA LEGALE', 'CHI SIAMO', '<b>ascolta</b>', 'PARLIAMONE', 'Chiedi un appuntamento')

    def make_parent(self):
        return self.home.get_parent()

    def visit(self, page):
        """La home nuova diventa quella del sito, come si fa dal pannello."""
        site = Site.objects.get(is_default_site=True)
        if site.root_page_id != page.pk:
            self.fill(self.open(reverse('wagtailsites:edit', args=[site.pk])), 'root_page', root_page=page.pk)
        return self.client_class().get('/')


class ServicesIndexPageTest(PageTestMixin, TestCase):
    model = ServicesIndexPage
    fields = {'intro': rich_text(TEXT)}
    shown = ('Pagina nuova', '<b>ascolta</b>')


class ServicePageTest(PageTestMixin, TestCase):
    model = ServicePage
    fields = {'subtitle': 'Separazioni e divorzi', 'body': rich_text(TEXT)}
    shown = ('Pagina nuova', 'Separazioni e divorzi', '<b>ascolta</b>')

    def make_parent(self):
        return self.home.add_child(instance=ServicesIndexPage(title='Aree', slug='aree'))

    def test_linked_area(self):
        area = ServiceAreaFactory(name='Famiglia')

        page = self.create(service_area=area.pk, **PUBLISH)

        self.assertEqual(page.service_area, area)
        self.assertEqual(area.get_page(), page)


class ArticleIndexPageTest(PageTestMixin, TestCase):
    model = ArticleIndexPage
    fields = {'intro': rich_text(TEXT)}
    shown = ('Pagina nuova', '<b>ascolta</b>')

    def test_only_one_index(self):
        self.create(**PUBLISH)

        choice = self.open(reverse('wagtailadmin_pages:add_subpage', args=[self.home.pk]))

        self.assertIsNotNone(choice.link('Pagina Contatti'))
        self.assertIsNone(choice.link('Pagina Indice Articoli'))


class ArticlePageTest(PageTestMixin, TestCase):
    model = ArticlePage
    fields = {'subtitle': 'Cosa sapere', 'body': rich_text(TEXT)}
    shown = ('Pagina nuova', 'Cosa sapere', '<b>ascolta</b>')

    def make_parent(self):
        return self.home.add_child(instance=ArticleIndexPage(title='Articoli', slug='articoli'))

    def test_classification_and_cover(self):
        """Categoria, aree e copertina scelte nel modulo arrivano sul sito e nel feed."""
        category, area, image = ArticleCategoryFactory(name='Guide'), ServiceAreaFactory(), ImageFactory()

        page = self.create(category=category.pk, service_areas=[area.pk], cover_image=image.pk,
                           body=rich_text(f'<p>{"parola " * 600}</p>'), **PUBLISH)

        self.assertEqual((page.category, list(page.service_areas.all()), page.cover_image, page.reading_time),
                         (category, [area], image, 3))
        self.assertContains(self.visit(page), 'Guide')
        self.assertContains(self.client_class().get('/articoli/?categoria=' + category.slug), 'Pagina nuova')
        self.assertContains(self.client_class().get('/articoli/feed/'), 'Pagina nuova')

    def test_links_lists_and_images_in_the_text(self):
        index = self.home.add_child(instance=ServicesIndexPage(title='Aree', slug='aree'))
        image = ImageFactory()
        body = rich_text(
            f'<p><a linktype="page" id="{index.pk}">Le aree</a></p>'
            '<ul><li>Primo passo</li></ul>'
            f'<embed embedtype="image" id="{image.pk}" format="fullwidth" alt="La sala riunioni"/>')

        response = self.visit(self.create(body=body, **PUBLISH))

        self.assertContains(response, 'href="/aree/"')
        self.assertContains(response, 'Primo passo</li>')
        self.assertContains(response, 'alt="La sala riunioni"')


class FormPageTestMixin(PageTestMixin):
    """Contatti e domiciliazioni ereditano dai moduli di Wagtail: campi, email e pagina di ringraziamento."""

    def test_form_fields_and_email(self):
        page = self.create(**{
            'form_fields-TOTAL_FORMS': '1', 'form_fields-0-id': '', 'form_fields-0-ORDER': '1',
            'form_fields-0-label': 'Come ci hai trovato', 'form_fields-0-field_type': 'singleline',
            'to_address': 'modulo@interno.test', 'subject': 'Dal sito', **PUBLISH})

        self.assertEqual([(f.label, f.field_type) for f in page.form_fields.all()],
                         [('Come ci hai trovato', 'singleline')])
        self.assertEqual((page.to_address, page.subject), ('modulo@interno.test', 'Dal sito'))

    def test_thank_you_page_preview(self):
        page = self.create()
        url = reverse('wagtailadmin_pages:preview_on_edit', args=[page.pk])

        response = self.preview(self.open(reverse('wagtailadmin_pages:edit', args=[page.pk])), url, mode='landing')

        self.assertContains(response, 'GRAZIE')
        self.assertContains(response, 'Ti <b>richiamiamo</b>')


class ContactPageTest(FormPageTestMixin, TestCase):
    model = ContactPage
    fields = {'intro': rich_text(TEXT), 'thank_you_text': rich_text('<p>Ti <b>richiamiamo</b></p>')}
    shown = ('Pagina nuova', '<b>ascolta</b>')


class DomiciliazioniPageTest(FormPageTestMixin, TestCase):
    model = DomiciliazioniPage
    fields = {
        'intro': rich_text(TEXT), 'service_description': rich_text('<p>Presenza in <b>udienza</b></p>'),
        'tribunali': 'Tribunale di Lecce\nTribunale di Brindisi',
        'thank_you_text': rich_text('<p>Ti <b>richiamiamo</b></p>'),
    }
    shown = ('<b>ascolta</b>', '<b>udienza</b>', 'Tribunale di Lecce', 'Tribunale di Brindisi')
