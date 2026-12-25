"""
Le factory devono produrre dati sempre validi rispetto ai modelli.
"""
from datetime import date, time
from decimal import Decimal

from django.test import TestCase

from booking.models import Appointment
from home.models import HomePage
from tests.factories import (
    FREE_MONDAY,
    AppointmentAttachmentFactory,
    AppointmentFactory,
    ArticleIndexPageFactory,
    ArticlePageFactory,
    AvailabilityRuleFactory,
    BlockedDateFactory,
    ContactPageFactory,
    DomiciliazioniDocumentFactory,
    DomiciliazioniPageFactory,
    DomiciliazioniSubmissionFactory,
    HomePageFactory,
    ServicePageFactory,
    ServicesIndexPageFactory,
    SiteSettingsFactory,
)


class AppointmentFactoryTest(TestCase):

    def test_default_is_unpaid_pending(self):
        appointment = AppointmentFactory()

        appointment.full_clean()
        self.assertEqual(appointment.status, 'pending')
        self.assertEqual(appointment.amount_paid, 0)
        self.assertEqual(appointment.paypal_payment_id, '')

    def test_dates_are_future_weekdays_and_never_collide(self):
        """Date nei giorni feriali e lontane, così il test non scade né dipende dall'ora."""
        dates = [a.date for a in AppointmentFactory.create_batch(12)]

        self.assertEqual(len(set(dates)), 12)
        for day in dates:
            self.assertGreaterEqual(day, date(2099, 1, 1))
            self.assertLess(day.weekday(), 5)

    def test_paypal_pending(self):
        """Ordine PayPal creato, cattura non ancora avvenuta."""
        first, second = AppointmentFactory.create_batch(2, paypal_pending=True)

        first.full_clean()
        self.assertEqual(first.status, 'pending')
        self.assertEqual(first.payment_method, 'paypal')
        self.assertEqual(first.amount_paid, 0)
        self.assertTrue(first.paypal_payment_id)
        self.assertNotEqual(first.paypal_payment_id, second.paypal_payment_id)

    def test_confirmed_is_paid_in_full(self):
        appointment = AppointmentFactory(confirmed=True, slot_count=3)

        appointment.full_clean()
        self.assertEqual(appointment.status, 'confirmed')
        self.assertEqual(appointment.payment_method, 'paypal')
        self.assertTrue(appointment.paypal_payment_id)
        self.assertEqual(appointment.amount_paid * 100, appointment.total_price_cents)

    def test_cancelled_paid_can_be_refunded(self):
        appointment = AppointmentFactory(cancelled_paid=True)

        appointment.full_clean()
        self.assertEqual(appointment.status, 'cancelled')
        self.assertTrue(appointment.paypal_payment_id)
        self.assertTrue(appointment.can_refund)

    def test_refunded_cannot_be_refunded_again(self):
        appointment = AppointmentFactory(refunded=True)

        appointment.full_clean()
        self.assertGreater(appointment.amount_paid, 0)
        self.assertIsNotNone(appointment.refunded_at)
        self.assertFalse(appointment.can_refund)

    def test_explicit_values_win_over_trait(self):
        appointment = AppointmentFactory(
            paypal_pending=True, paypal_payment_id='ORDINE-A', amount_paid=Decimal('1.00')
        )

        self.assertEqual(appointment.paypal_payment_id, 'ORDINE-A')
        self.assertEqual(appointment.amount_paid, Decimal('1.00'))


class AvailabilityFactoriesTest(TestCase):

    def test_rule_opens_slots_and_blocked_date_closes_them(self):
        AvailabilityRuleFactory().full_clean()
        self.assertEqual(Appointment.get_available_slots(FREE_MONDAY)[0], time(9, 0))

        BlockedDateFactory(date=FREE_MONDAY).full_clean()
        self.assertEqual(Appointment.get_available_slots(FREE_MONDAY), [])

    def test_blocked_dates_do_not_hit_generated_appointments(self):
        blocked = {b.date for b in BlockedDateFactory.create_batch(10)}
        booked = {a.date for a in AppointmentFactory.create_batch(50)}

        self.assertEqual(len(blocked), 10)
        self.assertFalse(blocked & booked)


class AttachmentFactoriesTest(TestCase):

    def test_appointment_attachment(self):
        attachment = AppointmentAttachmentFactory()

        attachment.full_clean()
        self.assertTrue(
            attachment.file.name.startswith(f'appointments/{attachment.appointment_id}/')
        )
        self.assertTrue(attachment.original_filename.endswith('.pdf'))
        self.assertTrue(attachment.file.read().startswith(b'%PDF'))

    def test_attachments_share_an_existing_appointment(self):
        appointment = AppointmentFactory()
        AppointmentAttachmentFactory.create_batch(2, appointment=appointment)

        self.assertEqual(appointment.attachments.count(), 2)

    def test_domiciliazioni_document(self):
        document = DomiciliazioniDocumentFactory(original_filename='atto.pdf')

        document.full_clean()
        document.submission.full_clean()
        self.assertEqual(document.original_filename, 'atto.pdf')
        self.assertEqual(document.submission.documents.get(), document)

    def test_domiciliazioni_submission(self):
        first, second = DomiciliazioniSubmissionFactory.create_batch(2)

        first.full_clean()
        self.assertEqual(first.status, 'pending')
        self.assertGreaterEqual(first.data_udienza, date(2099, 1, 1))
        self.assertNotEqual(first.numero_rg, second.numero_rg)

    def test_site_settings_are_one_row_per_site(self):
        first = SiteSettingsFactory(email='info@studio.test')
        first.full_clean()

        second = SiteSettingsFactory(phone='+39 0832 111111')

        self.assertEqual((second.pk, second.email), (first.pk, 'info@studio.test'))


class PageFactoriesTest(TestCase):

    def test_pages_are_valid_and_open(self):
        factories = (HomePageFactory, ServicesIndexPageFactory, ServicePageFactory, ArticleIndexPageFactory,
                     ArticlePageFactory, ContactPageFactory, DomiciliazioniPageFactory)
        for page_factory in factories:
            with self.subTest(page_factory=page_factory.__name__):
                page = page_factory()

                page.full_clean()
                self.assertContains(self.client.get(page.url), page.title)

    def test_there_is_one_home_and_one_page_per_section(self):
        first, second = ArticlePageFactory.create_batch(2)
        ServicePageFactory()

        self.assertNotEqual(first.url, second.url)
        self.assertEqual(first.get_parent(), second.get_parent())
        self.assertEqual(HomePage.objects.count(), 1)
        self.assertEqual(HomePage.objects.get().get_children().count(), 2)

    def test_explicit_parent_and_fields(self):
        index = ArticleIndexPageFactory(title='Notizie', slug='notizie')
        article = ArticlePageFactory(parent=index, title='Sfratto per morosità', live=False)

        self.assertEqual(article.get_parent().specific, index)
        self.assertEqual(article.slug, 'sfratto-per-morosita')
        self.assertFalse(article.live)
        self.assertEqual(HomePageFactory(hero_location='Bari').hero_location, 'Bari')
