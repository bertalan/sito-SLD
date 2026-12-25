"""
Pagamenti Stripe: webhook e ritorno del cliente.
"""
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.test import override_settings

from booking.models import Appointment
from tests.factories import AppointmentFactory
from tests.paypal import LivePaymentTestCase
from tests.stripe import WEBHOOK_SECRET, active_stripe, post_webhook, stripe_session


class WebhookAccessTest(LivePaymentTestCase):
    """Il webhook vale solo con Stripe attivo e un segreto che nessun altro conosce."""

    def assert_rejected(self, appointment, response, status_code=403):
        self.assertEqual(response.status_code, status_code)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'pending')
        self.assertEqual(appointment.amount_paid, 0)
        self.assertEqual(mail.outbox, [])

    @override_settings(STRIPE_MODE='off', STRIPE_WEBHOOK_SECRET='whsec_xxx')
    def test_forged_event_on_the_live_configuration(self):
        appointment = AppointmentFactory(paypal_pending=True)

        response = post_webhook(self.client, stripe_session(appointment), 'whsec_xxx')

        self.assert_rejected(appointment, response)

    @override_settings(STRIPE_MODE='off', STRIPE_WEBHOOK_SECRET=WEBHOOK_SECRET)
    def test_stripe_off_rejects_even_a_valid_signature(self):
        appointment = AppointmentFactory(stripe_pending=True)

        self.assert_rejected(appointment, post_webhook(self.client, stripe_session(appointment)))

    @override_settings(PAYMENT_MODE='demo', STRIPE_MODE='off')
    def test_stripe_off_rejects_in_demo_mode_too(self):
        """La configurazione dello STAGE."""
        appointment = AppointmentFactory(paypal_pending=True)

        self.assert_rejected(appointment, post_webhook(self.client, stripe_session(appointment)))

    @active_stripe
    def test_empty_or_placeholder_secret(self):
        secrets = ('', 'xxx', 'whsec_xxx', 'whsec_' + 'x' * 32, 'whsec_your_stripe_webhook_secret_goes_here')
        for secret in secrets:
            with self.subTest(secret), self.settings(STRIPE_WEBHOOK_SECRET=secret):
                appointment = AppointmentFactory(stripe_pending=True)

                response = post_webhook(self.client, stripe_session(appointment), secret)

                self.assert_rejected(appointment, response)

    @active_stripe
    def test_wrong_or_missing_signature(self):
        appointment = AppointmentFactory(stripe_pending=True)
        session = stripe_session(appointment)

        self.assert_rejected(appointment, post_webhook(self.client, session, 'whsec_altro'), 400)
        self.assert_rejected(
            appointment, post_webhook(self.client, session, HTTP_STRIPE_SIGNATURE=''), 400)

    @active_stripe
    def test_real_secret_confirms(self):
        appointment = AppointmentFactory(stripe_pending=True)

        response = post_webhook(self.client, stripe_session(appointment))

        self.assertEqual(response.status_code, 200)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')
        self.assertEqual(appointment.amount_paid, Decimal('60.00'))
        self.assertEqual(len(mail.outbox), 2)


@active_stripe
class StripeCollectionTest(LivePaymentTestCase):
    """Le stesse regole dal webhook e dal ritorno del cliente."""

    def setUp(self):
        super().setUp()
        retrieve = patch('stripe.checkout.Session.retrieve')
        self.retrieve = retrieve.start()
        self.addCleanup(retrieve.stop)

    def webhook(self, session):
        response = post_webhook(self.client, session)
        self.assertEqual(response.status_code, 200)
        return response

    def customer_return(self, session):
        self.retrieve.return_value = session
        response = self.client.get('/prenota/success/', {'session_id': session['id']})
        self.assertEqual(response.status_code, 200)
        return response

    def through_both_channels(self):
        for channel in (self.webhook, self.customer_return):
            with self.subTest(channel.__name__):
                yield channel

    def assert_needs_the_studio(self, appointment, amount='60.00', status='pending'):
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, status)
        self.assertEqual(appointment.amount_paid, Decimal(amount))

    def test_paid_session_confirms(self):
        for channel in self.through_both_channels():
            appointment = AppointmentFactory(stripe_pending=True)

            channel(stripe_session(appointment))

            appointment.refresh_from_db()
            self.assertEqual(appointment.status, 'confirmed')
            self.assertEqual(appointment.amount_paid, Decimal('60.00'))

    def test_paid_session_without_payment_intent_is_not_lost(self):
        """Resta il codice della sessione, con cui lo studio trova il pagamento su Stripe."""
        for channel in self.through_both_channels():
            mail.outbox.clear()
            appointment = AppointmentFactory(stripe_pending=True)

            channel(stripe_session(appointment, payment_intent=None))
            channel(stripe_session(appointment, payment_intent=None))

            appointment.refresh_from_db()
            self.assertEqual(
                (appointment.status, appointment.amount_paid, appointment.stripe_payment_intent_id),
                ('confirmed', Decimal('60.00'), 'cs_test_1'))
            self.assertEqual(len(mail.outbox), 2)

    def test_webhook_and_return_confirm_and_notify_once(self):
        appointment = AppointmentFactory(stripe_pending=True)

        self.webhook(stripe_session(appointment))
        self.customer_return(stripe_session(appointment))

        self.assertEqual(len(mail.outbox), 2)

    def test_unpaid_session_changes_nothing(self):
        for channel in self.through_both_channels():
            appointment = AppointmentFactory(stripe_pending=True)

            channel(stripe_session(appointment, payment_status='unpaid'))

            self.assert_needs_the_studio(appointment, amount=0)

    def test_wrong_amount_or_currency_is_recorded_but_not_confirmed(self):
        for channel in self.through_both_channels():
            for fields, amount in (({'amount_total': 5999}, '59.99'), ({'currency': 'usd'}, '60.00')):
                appointment = AppointmentFactory(stripe_pending=True)

                with self.assertLogs('booking', 'ERROR') as logs:
                    channel(stripe_session(appointment, **fields))

                self.assert_needs_the_studio(appointment, amount)
                self.assertIn('da verificare a mano', ' '.join(logs.output))

    def test_booking_to_be_paid_with_paypal_is_not_confirmed(self):
        for channel in self.through_both_channels():
            appointment = AppointmentFactory(paypal_pending=True)

            channel(stripe_session(appointment))
            # Stripe può consegnare due volte lo stesso evento
            channel(stripe_session(appointment))

            self.assert_needs_the_studio(appointment)

    def test_customer_is_told_to_contact_the_studio(self):
        appointment = AppointmentFactory(stripe_pending=True)

        response = self.customer_return(stripe_session(appointment, amount_total=5999))

        self.assertContains(response, 'contatta lo studio')
        self.assertContains(response, f'prenotazione n. {appointment.pk}')
        self.assertNotContains(response, appointment.last_name)

    def test_cancelled_booking_is_never_reconfirmed(self):
        for channel in self.through_both_channels():
            appointment = AppointmentFactory(stripe_pending=True, status='cancelled')

            channel(stripe_session(appointment))

            self.assert_needs_the_studio(appointment, status='cancelled')
            self.assertTrue(appointment.can_refund)

    def test_malformed_booking_number(self):
        appointment = AppointmentFactory(stripe_pending=True)
        for channel in self.through_both_channels():
            for value in ('abc', '', '1 or 1=1', '9' * 30, '1\x00', '-1'):
                channel(stripe_session(appointment, metadata={'appointment_id': value}))
            channel(stripe_session(appointment, metadata={}))

            self.assert_needs_the_studio(appointment, amount=0)

    @override_settings(STRIPE_MODE='off')
    def test_stripe_off_does_not_even_ask_stripe(self):
        appointment = AppointmentFactory(stripe_pending=True)

        self.customer_return(stripe_session(appointment))

        self.retrieve.assert_not_called()
        self.assert_needs_the_studio(appointment, amount=0)
        self.assertFalse(Appointment.objects.exclude(status='pending').exists())
