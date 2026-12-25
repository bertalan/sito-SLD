"""
Stripe spento, come sul LIVE: nessuno lo vede, nessuno lo usa e PayPal è il predefinito.
"""
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse

from booking.models import Appointment
from booking.payment_service import refund_payment
from tests.factories import AppointmentFactory
from tests.paypal import LivePaymentTestCase
from tests.stripe import active_stripe

EDIT_PAGES = {'Wagtail': 'wagtailsnippets_booking_appointment:edit', 'Django': 'admin:booking_appointment_change'}
ADD_PAGES = {'Wagtail': 'wagtailsnippets_booking_appointment:add', 'Django': 'admin:booking_appointment_add'}

CARD = 'Carta di credito'


class StripeOffTest(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        self.client.force_login(
            get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))

    def test_customer_never_sees_it(self):
        link = AppointmentFactory(stripe_pending=True).get_payment_link_url()

        for url in ('/prenota/', link):
            page = self.client.get(url)
            self.assertContains(page, 'PayPal')
            for text in (CARD, 'Paga con Carta', 'Stripe', 'value="stripe"'):
                self.assertNotContains(page, text)

    def test_studio_never_sees_it(self):
        unpaid = AppointmentFactory(stripe_pending=True)
        urls = [
            *(reverse(name) for name in ADD_PAGES.values()),
            *(reverse(name, args=[unpaid.pk]) for name in EDIT_PAGES.values()),
            reverse('booking_send_payment_link', args=[unpaid.pk]),
        ]
        for url in urls:
            with self.subTest(url):
                page = self.client.get(url)
                self.assertContains(page, 'value="paypal"')
                self.assertNotContains(page, 'value="stripe"')

    def test_booking_already_paid_by_card_keeps_its_method(self):
        paid = AppointmentFactory(stripe_pending=True, status='confirmed', amount_paid=60)

        for name in EDIT_PAGES.values():
            with self.subTest(name):
                self.assertContains(
                    self.client.get(reverse(name, args=[paid.pk])), '<option value="stripe" selected>')

    @active_stripe
    def test_studio_sees_it_when_it_is_on(self):
        for name in ADD_PAGES.values():
            with self.subTest(name):
                self.assertContains(self.client.get(reverse(name)), '<option value="stripe">')

    def test_paypal_is_the_default(self):
        self.assertEqual(Appointment().payment_method, 'paypal')
        for name in ADD_PAGES.values():
            with self.subTest(name):
                self.assertContains(self.client.get(reverse(name)), '<option value="paypal" selected>')

    def test_keys_are_not_needed(self):
        paid = AppointmentFactory(stripe_pending=True, status='cancelled', amount_paid=60)
        link = AppointmentFactory(paypal_pending=True).get_payment_link_url()
        with override_settings():
            del settings.STRIPE_PUBLIC_KEY, settings.STRIPE_SECRET_KEY, settings.STRIPE_WEBHOOK_SECRET

            self.assertEqual(self.client.get('/prenota/').status_code, 200)
            self.assertEqual(self.client.get(link).status_code, 200)
            self.assertIn('paypal.com', self.checkout('paypal'))
            self.assertEqual(self.client.post('/prenota/webhook/').status_code, 403)
            self.assertIn('Stripe è spento', refund_payment(paid)['error'])

    @patch('stripe.Refund.create')
    def test_card_payment_is_refunded_from_the_stripe_account(self, create):
        paid = AppointmentFactory(stripe_pending=True, status='cancelled', amount_paid=60)

        result = refund_payment(paid)

        self.assertEqual(result, {'success': False, 'error': (
            'Stripe è spento nella configurazione del sito: fai il rimborso direttamente dal tuo account Stripe.')})
        create.assert_not_called()
        self.assertTrue(paid.can_refund)


class DefaultMethodTest(LivePaymentTestCase):

    def test_request_without_a_method_goes_to_paypal(self):
        self.assertIn('paypal.com', self.checkout(None))

    @active_stripe
    def test_paypal_comes_first_when_both_are_on(self):
        self.assertIn('paypal.com', self.checkout(None))

    @active_stripe
    @override_settings(PAYPAL_MODE='off')
    def test_stripe_alone(self):
        link = AppointmentFactory(paypal_pending=True).get_payment_link_url()

        self.assertContains(self.client.get(link), 'Paga con Carta')
