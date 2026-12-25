"""
La modalità demo dipende solo dalla configurazione, mai dall'URL.
"""
from decimal import Decimal
from unittest.mock import patch

import stripe
from django.core import mail
from django.test import override_settings

from booking.models import Appointment
from tests.factories import AppointmentFactory
from tests.network import NoExternalCallsMixin
from tests.paypal import LivePaymentTestCase, PaymentTestCase


class DemoParameterTest(LivePaymentTestCase):
    """Con i pagamenti veri, demo=1 nell'URL non vale nulla."""

    def test_paypal_order_not_approved_is_not_confirmed(self):
        appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(appointment, approved=False)

        self.client.get('/prenota/paypal/execute/', {
            'appointment_id': appointment.pk,
            'token': appointment.paypal_payment_id,
            'demo': '1',
        })

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'pending')
        self.assertEqual(appointment.amount_paid, 0)
        self.assertEqual(mail.outbox, [])

    @patch('stripe.checkout.Session.retrieve')
    def test_stripe_session_unknown_to_stripe_is_not_confirmed(self, retrieve):
        retrieve.side_effect = stripe.error.InvalidRequestError('No such session', 'id')
        appointment = AppointmentFactory(stripe_pending=True)

        response = self.client.get('/prenota/success/', {
            'session_id': appointment.stripe_payment_intent_id,
            'demo': '1',
        })

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'pending')
        self.assertEqual(mail.outbox, [])
        self.assertNotContains(response, appointment.last_name)


@override_settings(PAYMENT_MODE='demo', STRIPE_MODE='sandbox', PAYPAL_MODE='sandbox')
class ConfiguredDemoTest(PaymentTestCase):
    """Con PAYMENT_MODE=demo la prenotazione si completa senza pagare."""

    def book(self, method):
        """Compila il modulo e segue i redirect, come fa il browser."""
        return self.client.get(self.checkout(method), follow=True)

    def assert_booked(self, response):
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.status, 'confirmed')
        self.assertEqual(appointment.amount_paid, Decimal('60.00'))
        self.assertContains(response, 'Anna Verdi')
        self.assertContains(response, 'Modalità Demo')
        self.assertEqual(len(mail.outbox), 2)

    def test_paypal(self):
        self.assert_booked(self.book('paypal'))

    def test_stripe(self):
        self.assert_booked(self.book('stripe'))

    @override_settings(STRIPE_MODE='off', PAYPAL_MODE='sandbox')
    def test_stripe_off_as_on_stage(self):
        self.assert_booked(self.book('paypal'))

    @override_settings(STRIPE_MODE='off', PAYPAL_MODE='off')
    def test_everything_off(self):
        self.assertEqual(self.checkout('deferred'), '/prenota/richiesta-ricevuta/')
        self.assertEqual(Appointment.objects.get().status, 'lead')

    def test_demo_parameter_is_not_needed(self):
        appointment = AppointmentFactory(stripe_pending=True, stripe_payment_intent_id='demo_stripe_1')

        self.client.get('/prenota/success/', {
            'session_id': appointment.stripe_payment_intent_id,
        })

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')

    def test_cancelled_booking_is_never_reconfirmed(self):
        paypal = AppointmentFactory(paypal_pending=True, paypal_payment_id='demo_paypal_1', status='cancelled')
        stripe_booking = AppointmentFactory(
            stripe_pending=True, stripe_payment_intent_id='demo_stripe_1', status='cancelled')

        self.return_from_paypal(paypal)
        self.client.get('/prenota/success/', {'session_id': stripe_booking.stripe_payment_intent_id})

        self.assertFalse(Appointment.objects.exclude(status='cancelled').exists())
        self.assertEqual(self.confirmations, [])


@override_settings(PAYMENT_MODE='demo', STRIPE_MODE='sandbox', PAYPAL_MODE='sandbox')
class RealPaymentWhenDemoStartsTest(NoExternalCallsMixin, PaymentTestCase):
    """Il sito passa in demo mentre un cliente sta pagando davvero."""

    def test_paypal_order_is_not_confirmed_without_the_money(self):
        for status in ('pending', 'cancelled'):
            with self.subTest(status):
                mail.outbox.clear()
                appointment = AppointmentFactory(paypal_pending=True, status=status)

                for _ in range(2):
                    response = self.return_from_paypal(appointment)

                self.assert_not_confirmed(appointment, response, status=status)
                self.assertEqual(appointment.amount_paid, 0)
                self.assertContains(response, 'Non ripetere il pagamento')
                [alert] = self.alerts
                for text in (appointment.paypal_payment_id, 'modalità demo', 'Importo: non noto', appointment.phone):
                    self.assertIn(text, alert.body)

    def test_stripe_payment_is_not_confirmed_without_the_money(self):
        appointment = AppointmentFactory(stripe_pending=True)

        response = self.client.get('/prenota/success/', {'session_id': appointment.stripe_payment_intent_id})

        self.assert_not_confirmed(appointment, response)
        self.assertEqual(appointment.amount_paid, 0)

    def test_what_was_already_collected_does_not_change(self):
        confirmed = AppointmentFactory(confirmed=True)
        to_check = AppointmentFactory(paypal_pending=True, amount_paid=Decimal('59.99'))

        self.assertIn('/prenota/success/', self.return_from_paypal(confirmed)['Location'])
        self.assertContains(self.return_from_paypal(to_check), 'PAGAMENTO<br/>RICEVUTO')

        self.assertEqual(self.alerts, [])
        to_check.refresh_from_db()
        self.assertEqual((to_check.status, to_check.amount_paid), ('pending', Decimal('59.99')))
