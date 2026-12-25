"""
La prenotazione ricorda il pagamento realmente incassato: è quello da rimborsare.
"""
from decimal import Decimal
from unittest.mock import patch

import stripe

from booking.models import Appointment
from booking.payment_service import refund_payment
from tests.factories import AppointmentFactory
from tests.paypal import LivePaymentTestCase
from tests.stripe import active_stripe, post_webhook, stripe_session


class CollectedPaymentTestCase(LivePaymentTestCase):

    def cancel_and_refund(self, appointment):
        """Lo studio annulla e rimborsa dall'admin."""
        appointment.status = 'cancelled'
        appointment.save()
        return refund_payment(appointment)


class PayPalTwoTabsTest(CollectedPaymentTestCase):
    """Link di pagamento aperto in due schede."""

    def setUp(self):
        super().setUp()
        self.appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(self.appointment)
        self.collected = self.appointment.paypal_payment_id
        self.link = self.appointment.get_payment_link_url()

    def pay_while(self, other_tab):
        self.paypal.during_capture = other_tab
        response = self.client_class().get('/prenota/paypal/execute/', {
            'appointment_id': self.appointment.pk, 'token': self.collected,
        })
        self.paypal.during_capture = None
        self.assertIn('/prenota/success/?token=', response.get('Location', ''))
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, 'confirmed')

    def assert_refundable(self):
        self.assertEqual(self.appointment.payment_method, 'paypal')
        self.assertEqual(self.appointment.paypal_payment_id, self.collected)

        result = self.cancel_and_refund(self.appointment)

        self.assertTrue(result['success'], result)
        self.assertEqual(self.paypal.refunds, [f'CAP{self.collected}'])

    def test_other_tab_creates_a_new_order(self):
        self.pay_while(lambda: self.client.post(self.link))

        self.assertEqual(len(self.paypal.orders), 2)
        self.assert_refundable()

    def test_other_tab_switches_to_stripe(self):
        self.pay_while(lambda: Appointment.objects.update(payment_method='stripe'))

        self.assert_refundable()

    def test_the_abandoned_order_is_not_collected_later(self):
        self.pay_while(lambda: self.client.post(self.link))
        [abandoned] = set(self.paypal.orders) - {self.collected}
        self.paypal.approve(abandoned)

        self.return_from_paypal(self.appointment, token=abandoned)

        self.assertEqual(len(self.paypal.captures), 1)


@active_stripe
class StripePaymentIntentTest(CollectedPaymentTestCase):

    def assert_refunds(self, appointment):
        with patch('stripe.Refund.create') as create:
            create.return_value.id = 're_1'
            result = self.cancel_and_refund(appointment)
        self.assertTrue(result['success'], result)
        self.assertEqual(create.call_args.kwargs['payment_intent'], f'pi_collected{appointment.pk}')

    def test_from_checkout_to_refund(self):
        """Alla creazione della sessione il PaymentIntent non esiste ancora."""
        with patch('stripe.checkout.Session.create') as create:
            create.return_value = stripe.checkout.Session.construct_from(
                {'id': 'cs_test_1', 'url': 'https://checkout.stripe.com/x', 'payment_intent': None}, 'sk_test_1')
            self.checkout('stripe')
        appointment = Appointment.objects.get()

        post_webhook(self.client, stripe_session(appointment))

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')
        self.assert_refunds(appointment)

    def test_collected_on_a_booking_switched_to_paypal(self):
        """Va verificata a mano, ma lo studio deve poterla rimborsare."""
        appointment = AppointmentFactory(paypal_pending=True)

        post_webhook(self.client, stripe_session(appointment))

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'pending')
        self.assert_refunds(appointment)


@active_stripe
class SecondPaymentTest(CollectedPaymentTestCase):
    """Un secondo incasso diverso non sostituisce il primo e lo studio lo viene a sapere."""

    def assert_first_payment_kept(self, appointment, status):
        order = appointment.paypal_payment_id
        for _ in range(2):  # Stripe può ripetere l'evento
            post_webhook(self.client, stripe_session(appointment))

        appointment.refresh_from_db()
        self.assertEqual(appointment.status, status)
        self.assertEqual(appointment.payment_method, 'paypal')
        self.assertEqual(appointment.paypal_payment_id, order)
        [alert] = self.alerts
        self.assertIn(f'pi_collected{appointment.pk}', alert.body)
        self.assertIn('due volte', alert.body)

    def test_on_a_confirmed_booking(self):
        self.assert_first_payment_kept(AppointmentFactory(confirmed=True), 'confirmed')

    def test_on_a_payment_still_to_be_verified(self):
        appointment = AppointmentFactory(paypal_pending=True, amount_paid=Decimal('59.99'))

        self.assert_first_payment_kept(appointment, 'pending')
        self.assertEqual(appointment.amount_paid, Decimal('59.99'))
