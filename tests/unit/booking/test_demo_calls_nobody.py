"""
Con PAYMENT_MODE=demo nessun percorso contatta Stripe o PayPal, nemmeno con le
chiavi vere e i fornitori accesi. Un rimborso demo si riconosce come simulato.
"""
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from wagtail.log_actions import registry
from wagtail.models import ModelLogEntry

from booking.models import Appointment
from booking.payment_service import refund_payment
from tests.factories import AppointmentFactory
from tests.network import NoExternalCallsMixin
from tests.paypal import PaymentTestCase
from tests.stripe import WEBHOOK_SECRET, post_webhook, stripe_session

METHODS = ('paypal', 'stripe')


@override_settings(
    PAYMENT_MODE='demo', STRIPE_MODE='live', PAYPAL_MODE='live', GOOGLE_CALENDAR_ICAL_URL='',
    STRIPE_SECRET_KEY='sk_live_1', STRIPE_WEBHOOK_SECRET=WEBHOOK_SECRET,
    PAYPAL_CLIENT_ID='client', PAYPAL_CLIENT_SECRET='secret')
class DemoTestCase(NoExternalCallsMixin, PaymentTestCase):

    def setUp(self):
        super().setUp()
        self.client.force_login(
            get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))

    def pay(self, method):
        """Prenotazione pagata in demo, seguendo i redirect come il browser."""
        response = self.client.get(self.checkout(method), follow=True)
        self.assertContains(response, 'Modalità Demo')
        appointment = Appointment.objects.latest('pk')
        self.assertEqual((appointment.status, appointment.payment_method), ('confirmed', method))
        return appointment

    def refund(self, appointment):
        """Rimborso dall'admin; restituisce i messaggi mostrati allo studio."""
        Appointment.objects.filter(pk=appointment.pk).update(status='cancelled')
        mail.outbox.clear()
        response = self.client.post(
            reverse('booking_refund', args=[appointment.pk]),
            {'expected_result': 3, 'captcha_result': 3}, follow=True)
        appointment.refresh_from_db()
        return ' '.join(str(message) for message in response.context['messages'])


class DemoPaymentTest(DemoTestCase):

    def test_unknown_stripe_session(self):
        response = self.client.get('/prenota/success/', {'session_id': 'cs_live_1'})

        self.assertNotContains(response, 'CONFERMATA')

    def test_stripe_webhook(self):
        appointment = AppointmentFactory(stripe_pending=True)

        post_webhook(self.client, stripe_session(appointment))

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'pending')

    def test_payment_link(self):
        for method in METHODS:
            with self.subTest(method):
                appointment = AppointmentFactory()
                page = self.client.get(reverse('booking_send_payment_link', args=[appointment.pk]))
                self.assertContains(page, 'pagamento sarà simulato')
                self.client.post(reverse('booking_send_payment_link', args=[appointment.pk]), {
                    'payment_method': method, 'expected_result': 3, 'captcha_result': 3})
                appointment.refresh_from_db()
                link = appointment.get_payment_link_url()

                self.assertContains(self.client.get(link), 'Modalità Demo')
                self.assertContains(self.client.post(link, follow=True), 'Modalità Demo')

                appointment.refresh_from_db()
                self.assertEqual((appointment.status, appointment.payment_method), ('confirmed', method))


class DemoRefundTest(DemoTestCase):

    def test_refund_is_simulated_and_says_so(self):
        for method in METHODS:
            with self.subTest(method):
                appointment = self.pay(method)

                message = self.refund(appointment)

                self.assertIn('Rimborso simulato', message)
                self.assertIn('nessun denaro è stato restituito', message)
                self.assertTrue(appointment.refund_id.startswith('demo_'))
                self.assertFalse(appointment.can_refund)
                self.assertEqual(mail.outbox, [])  # il cliente non deve credere di riavere denaro
                entry = ModelLogEntry.objects.filter(action='booking.refund').latest('pk')
                self.assertIn('Rimborso simulato', registry.get_formatter(entry).format_message(entry))

    def test_confirmation_page_says_it_is_a_simulation(self):
        appointment = self.pay('paypal')
        Appointment.objects.update(status='cancelled')

        self.assertContains(
            self.client.get(reverse('booking_refund', args=[appointment.pk])), 'rimborso sarà simulato')

    def test_real_payment_is_not_marked_as_refunded(self):
        """Tornati in modalità live il rimborso vero deve essere ancora possibile."""
        for paid in (AppointmentFactory(cancelled_paid=True),
                     AppointmentFactory(stripe_pending=True, status='cancelled', amount_paid=60)):
            with self.subTest(paid.payment_method):
                message = self.refund(paid)

                self.assertIn('questo pagamento non è simulato', message)
                self.assertTrue(paid.can_refund)
                self.assertEqual(mail.outbox, [])


class GuardTest(DemoTestCase):
    """La guardia vede davvero una chiamata, anche se il sito ne intercetta l'errore."""

    @override_settings(PAYMENT_MODE='live')
    def test_real_refund_is_noticed(self):
        self.assertFalse(refund_payment(AppointmentFactory(cancelled_paid=True))['success'])

        self.assertEqual(self.external_calls, ['api-m.paypal.com'])
        self.external_calls.clear()
