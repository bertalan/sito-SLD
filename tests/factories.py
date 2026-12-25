"""
Factory per i test (factory_boy). Producono sempre dati validi per i modelli.

Le date sono fisse e lontane nel futuro: non dipendono da quando girano i test.
Quale giorno tocchi a un singolo oggetto dipende invece dall'ordine dei test:
se la data conta, passarla in modo esplicito, ad esempio date=FREE_MONDAY.
La pagina di prenotazione mostra solo i prossimi 60 giorni: anche lì serve
una data esplicita.
"""
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import factory
from wagtail.images.models import Image
from wagtail.models import Site
from wagtail_factories import PageFactory

from articles.models import ArticleCategory, ArticleIndexPage, ArticlePage
from booking.models import (
    Appointment,
    AppointmentAttachment,
    AvailabilityRule,
    BlockedDate,
)
from contact.models import ContactPage
from domiciliazioni.models import DomiciliazioniDocument, DomiciliazioniPage, DomiciliazioniSubmission
from home.models import HomePage
from services.models import ServiceArea, ServicePage, ServicesIndexPage
from sld_project.models import SiteSettings
from sld_project.tests import setup_wagtail_home

# Lunedì che nessuna factory usa da sola: libero per i test con data esplicita
FREE_MONDAY = date(2098, 1, 6)

# Lunedì da cui partono le date generate
_FIRST_MONDAY = date(2099, 1, 5)

# Dove arrivano gli avvisi allo studio con SiteSettingsFactory
STUDIO_INBOX = 'avvisi@interno.test'

# Il minimo che libmagic riconosce come application/pdf
PDF_BYTES = b'%PDF-1.4\n%%EOF\n'


def _weekday(n):
    """n-esimo giorno feriale (lunedì-venerdì) a partire da _FIRST_MONDAY."""
    return _FIRST_MONDAY + timedelta(weeks=n // 5, days=n % 5)


def _full_price(appointment):
    return Decimal(appointment.slot_count * SiteSettings.get_current().booking_price_cents) / 100


class AppointmentFactory(factory.django.DjangoModelFactory):
    """
    Senza trait: prenotazione appena creata, in attesa e senza pagamento.

    I trait descrivono pagamenti PayPal, il metodo usato sul LIVE:
    - lead: il pagamento non è partito, cliente da ricontattare
    - paypal_pending: ordine PayPal creato, non ancora incassato
    - stripe_pending: l'eccezione, sessione Stripe creata e non ancora pagata
    - confirmed: pagata per intero e confermata
    - cancelled_paid: pagata e poi annullata, ancora da rimborsare
    - refunded: come cancelled_paid, ma già rimborsata

    video si combina con gli altri: consulenza in videochiamata, con link Jitsi.
    """

    class Meta:
        model = Appointment

    first_name = 'Anna'
    last_name = 'Verdi'
    email = factory.Sequence(lambda n: f'cliente{n}@example.com')
    phone = '+39 06 1234567'
    notes = 'Richiesta di consulenza'
    date = factory.Sequence(_weekday)
    time = time(10, 0)
    slot_count = 1

    class Params:
        video = factory.Trait(consultation_type='video')
        lead = factory.Trait(status='lead')
        paypal_pending = factory.Trait(
            status='pending',
            payment_method='paypal',
            # 17 caratteri, come gli ID ordine PayPal veri
            paypal_payment_id=factory.Sequence(lambda n: f'TESTORDER{n:08d}'),
        )
        stripe_pending = factory.Trait(
            status='pending',
            payment_method='stripe',
            stripe_payment_intent_id=factory.Sequence(lambda n: f'pi_test{n:08d}'),
        )
        confirmed = factory.Trait(
            paypal_pending=True,
            status='confirmed',
            amount_paid=factory.LazyAttribute(_full_price),
        )
        cancelled_paid = factory.Trait(
            confirmed=True,
            status='cancelled',
        )
        refunded = factory.Trait(
            cancelled_paid=True,
            refund_id=factory.Sequence(lambda n: f'TESTREFUND{n:07d}'),
            refunded_at=datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc),
        )


class AppointmentAttachmentFactory(factory.django.DjangoModelFactory):

    class Meta:
        model = AppointmentAttachment

    appointment = factory.SubFactory(AppointmentFactory)
    original_filename = factory.Sequence(lambda n: f'documento_{n}.pdf')
    file = factory.django.FileField(
        filename=factory.SelfAttribute('..original_filename'), data=PDF_BYTES
    )


class AvailabilityRuleFactory(factory.django.DjangoModelFactory):
    """Lunedì 9-13. Per un altro giorno: weekday=appointment.date.weekday()."""

    class Meta:
        model = AvailabilityRule

    name = 'Mattina'
    weekday = 0
    start_time = time(9, 0)
    end_time = time(13, 0)


class BlockedDateFactory(factory.django.DjangoModelFactory):
    """Solo sabati, così non tocca mai i giorni feriali di AppointmentFactory."""

    class Meta:
        model = BlockedDate

    date = factory.Sequence(lambda n: _FIRST_MONDAY + timedelta(weeks=n, days=5))
    reason = 'Chiusura studio'


class DomiciliazioniSubmissionFactory(factory.django.DjangoModelFactory):

    class Meta:
        model = DomiciliazioniSubmission

    nome_avvocato = 'Avv. Luca Bianchi'
    email = factory.Sequence(lambda n: f'avvocato{n}@example.com')
    telefono = '+39 06 7654321'
    ordine_appartenenza = 'Roma'
    tribunale = 'roma'
    tipo_udienza = 'civile'
    numero_rg = factory.Sequence(lambda n: f'{n + 1}/2098')
    parti_causa = 'Rossi contro Neri'
    data_udienza = factory.Sequence(_weekday)
    ora_udienza = time(9, 30)
    attivita_richieste = 'Mera comparizione'


class DomiciliazioniDocumentFactory(factory.django.DjangoModelFactory):

    class Meta:
        model = DomiciliazioniDocument

    submission = factory.SubFactory(DomiciliazioniSubmissionFactory)
    original_filename = factory.Sequence(lambda n: f'atto_{n}.pdf')
    file = factory.django.FileField(
        filename=factory.SelfAttribute('..original_filename'), data=PDF_BYTES
    )


class ServiceAreaFactory(factory.django.DjangoModelFactory):

    class Meta:
        model = ServiceArea

    name = factory.Sequence(lambda n: f'Area {n}')
    slug = factory.Sequence(lambda n: f'area-{n}')
    icon = 'scale'
    short_description = 'Assistenza e consulenza.'


class ArticleCategoryFactory(factory.django.DjangoModelFactory):

    class Meta:
        model = ArticleCategory

    name = factory.Sequence(lambda n: f'Categoria {n}')
    slug = factory.Sequence(lambda n: f'categoria-{n}')


class ImageFactory(factory.django.DjangoModelFactory):

    class Meta:
        model = Image

    title = 'Foto dello studio'
    file = factory.django.ImageField(filename='studio.jpg', width=640, height=480)


class SiteSettingsFactory(factory.django.DjangoModelFactory):
    """
    Compila Impostazioni Studio del sito predefinito: solo i campi obbligatori, più quelli
    indicati. La riga è una per sito, quindi se c'è già si aggiorna.
    """

    class Meta:
        model = SiteSettings

    site = factory.LazyFunction(lambda: Site.objects.get(is_default_site=True))
    lawyer_name = 'Avv. Anna Bianchi'
    province = 'Puglia'
    alert_email = STUDIO_INBOX

    @classmethod
    def _create(cls, model_class, *args, site, **fields):
        return model_class.objects.update_or_create(site=site, defaults=fields)[0]


class HomePageFactory(PageFactory):
    """La home è una per sito: se c'è già si aggiorna con i campi indicati."""

    class Meta:
        model = HomePage

    title = 'Home'

    @classmethod
    def _create(cls, model_class, *args, parent=None, slug=None, **fields):
        home = setup_wagtail_home()
        for name, value in fields.items():
            setattr(home, name, value)
        home.save()
        return home


class SectionPageFactory(PageFactory):
    """Pagina sotto la home, una per indirizzo: chiederla di nuovo restituisce la stessa."""

    class Meta:
        abstract = True
        django_get_or_create = ('slug', 'parent')

    parent = factory.SubFactory(HomePageFactory)


class ServicesIndexPageFactory(SectionPageFactory):

    class Meta:
        model = ServicesIndexPage

    title = 'Aree di attività'
    slug = 'aree-attivita'


class ArticleIndexPageFactory(SectionPageFactory):

    class Meta:
        model = ArticleIndexPage

    title = 'Articoli e approfondimenti'


class ContactPageFactory(SectionPageFactory):

    class Meta:
        model = ContactPage

    title = 'Contatti'


class DomiciliazioniPageFactory(SectionPageFactory):

    class Meta:
        model = DomiciliazioniPage

    title = 'Domiciliazioni'


class ServicePageFactory(PageFactory):

    class Meta:
        model = ServicePage

    parent = factory.SubFactory(ServicesIndexPageFactory)
    title = factory.Sequence(lambda n: f'Area {n}')
    body = '<p>Testo di prova.</p>'


class ArticlePageFactory(PageFactory):

    class Meta:
        model = ArticlePage

    parent = factory.SubFactory(ArticleIndexPageFactory)
    title = factory.Sequence(lambda n: f'Articolo {n}')
    body = '<p>Testo di prova.</p>'
    first_published_at = factory.LazyFunction(lambda: datetime.now(timezone.utc))
