"""
La pagina di successo mostra i dati solo a chi arriva dal proprio pagamento.
"""
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import stripe
from django.core import mail, signing
from django.utils import timezone

from booking.models import Appointment
from tests.factories import AppointmentFactory
from tests.paypal import LivePaymentTestCase
from tests.stripe import active_stripe, stripe_session

SUCCESS = '/prenota/success/'


class SuccessPageTestCase(LivePaymentTestCase):

    def assert_shows(self, response, appointment):
        self.assertContains(response, appointment.last_name)
        self.assertContains(response, appointment.jitsi_url)

    def assert_generic(self, response, appointment):
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, appointment.last_name)
        self.assertNotContains(response, appointment.videocall_code)
        self.assertNotContains(response, 'CONFERMATA')


class PayPalSuccessPageTest(SuccessPageTestCase):

    def pay(self):
        """Prenotazione video pagata; restituisce anche l'URL di arrivo."""
        appointment = AppointmentFactory(paypal_pending=True, video=True)
        self.paypal.add_order(appointment)
        return appointment, self.return_from_paypal(appointment).url

    def test_payer_sees_own_booking(self):
        appointment, url = self.pay()

        response = self.client.get(url)

        self.assert_shows(response, appointment)
        self.assertIn('no-store', response['Cache-Control'])

    def test_id_alone_shows_nothing(self):
        appointment = AppointmentFactory(confirmed=True, video=True)

        response = self.client.get(SUCCESS, {'appointment_id': appointment.pk})

        self.assert_generic(response, appointment)

    def test_existing_and_missing_ids_look_the_same(self):
        appointment = AppointmentFactory(confirmed=True, video=True)

        pages = []
        for pk in (appointment.pk, appointment.pk + 1):
            response = self.client.get(SUCCESS, {'appointment_id': pk})
            self.assertEqual(response.status_code, 200)
            # I meta tag ripetono l'URL richiesto: è l'unica differenza ammessa
            pages.append(response.content.decode().replace(f'appointment_id={pk}', 'appointment_id=N'))

        self.assertEqual(*pages)

    def test_forged_tokens_show_nothing(self):
        appointment, url = self.pay()
        token = parse_qs(urlparse(url).query)['token'][0]
        forged = {
            'solo ID': str(appointment.pk),
            'manomesso': token[:-1] + ('A' if token[-1] != 'A' else 'B'),
            'firmato per altro': signing.dumps(appointment.pk, salt='altro'),
            'vuoto': '',
        }

        for name, value in forged.items():
            with self.subTest(name):
                self.assert_generic(self.client.get(SUCCESS, {'token': value}), appointment)

    def test_token_expires(self):
        appointment, url = self.pay()
        tomorrow = (timezone.now() + timedelta(days=1)).timestamp()

        with patch('django.core.signing.time.time', return_value=tomorrow):
            response = self.client.get(url)

        self.assert_generic(response, appointment)

    def test_token_of_cancelled_booking_shows_nothing(self):
        appointment, url = self.pay()
        Appointment.objects.filter(pk=appointment.pk).update(status='cancelled')

        self.assert_generic(self.client.get(url), appointment)


@active_stripe
class StripeSuccessPageTest(SuccessPageTestCase):

    def setUp(self):
        super().setUp()
        retrieve = patch('stripe.checkout.Session.retrieve')
        self.retrieve = retrieve.start()
        self.addCleanup(retrieve.stop)

    def test_payer_sees_own_booking(self):
        """Dal link di ritorno che il sito stesso consegna a Stripe."""
        with patch('stripe.checkout.Session.create') as create:
            create.return_value = stripe.checkout.Session.construct_from(
                {'id': 'cs_test_1', 'url': 'https://checkout.stripe.com/x', 'payment_intent': 'pi_1'},
                'sk_test')
            self.checkout('stripe', consultation_type='video')
        appointment = Appointment.objects.get()
        self.retrieve.return_value = stripe_session(appointment)

        # Stripe sostituisce il segnaposto così com'è scritto
        response = self.client.get(
            create.call_args.kwargs['success_url'].replace('{CHECKOUT_SESSION_ID}', 'cs_test_1'))

        self.retrieve.assert_called_once_with('cs_test_1')
        self.assert_shows(response, appointment)

    def test_session_id_alone_confirms_but_shows_nothing(self):
        appointment = AppointmentFactory(stripe_pending=True, video=True)
        self.retrieve.return_value = stripe_session(appointment)

        response = self.client.get(SUCCESS, {'session_id': 'cs_test_1'})

        self.assert_generic(response, appointment)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')
        self.assertEqual(len(mail.outbox), 2)
