"""
Un lead non è una prenotazione: non si paga e non si conferma da solo. Prende
l'orario solo quando lo studio invia il link, se nel frattempo è rimasto libero.
"""
from datetime import time
from decimal import Decimal

import requests
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from booking.models import Appointment
from tests.factories import FREE_MONDAY, AppointmentFactory
from tests.paypal import LivePaymentTestCase
from tests.stripe import active_stripe, post_webhook, stripe_session


class MoneyOnALeadTest(LivePaymentTestCase):
    """Denaro arrivato per una richiesta da ricontattare: decide lo studio."""

    def assert_left_to_the_studio(self, lead):
        lead.refresh_from_db()
        self.assertEqual((lead.status, lead.amount_paid), ('lead', Decimal('60.00')))
        self.assertEqual(self.confirmations, [])
        [alert] = self.alerts
        self.assertIn('era tra quelle da ricontattare', alert.body)

    def test_paypal_order_collected_before_becoming_a_lead(self):
        appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(appointment)
        self.paypal.fail_capture(requests.ReadTimeout('timeout'), collected=True)
        self.return_from_paypal(appointment)
        mail.outbox.clear()
        Appointment.objects.update(status='lead')

        response = self.return_from_paypal(appointment)

        self.assertContains(response, 'verificata a mano')
        self.assert_left_to_the_studio(appointment)

    @active_stripe
    def test_stripe_session_paid_after_becoming_a_lead(self):
        lead = AppointmentFactory(stripe_pending=True, status='lead')

        post_webhook(self.client, stripe_session(lead))

        self.assert_left_to_the_studio(lead)


class WhoCanPayTest(TestCase):

    def test_by_status(self):
        for fields, can_be_paid, can_send_link in (
            ({'status': 'pending'}, True, True),
            ({'status': 'lead'}, False, True),
            ({'status': 'pending', 'amount_paid': 60}, False, False),
            ({'status': 'lead', 'amount_paid': 60}, False, False),
            ({'status': 'confirmed'}, False, False),
            ({'status': 'completed'}, False, False),
            ({'status': 'cancelled'}, False, False),
        ):
            with self.subTest(**fields):
                appointment = AppointmentFactory(**fields)
                self.assertEqual(
                    (appointment.can_be_paid, appointment.can_send_payment_link), (can_be_paid, can_send_link))


class LinkForALeadTest(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        self.client.force_login(
            get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))
        self.lead = AppointmentFactory(date=FREE_MONDAY, time=time(10, 0), slot_count=2, lead=True)

    def send_link(self):
        response = self.client.post(
            reverse('booking_send_payment_link', args=[self.lead.pk]),
            {'payment_method': 'paypal', 'expected_result': 3, 'captcha_result': 3}, follow=True)
        self.lead.refresh_from_db()
        return ' '.join(str(message) for message in response.context['messages'])

    def test_overlapping_booking_with_another_start(self):
        """L'ora di inizio è diversa, quindi il vincolo del database non se ne accorge."""
        for start, slots in ((time(10, 30), 1), (time(9, 30), 2), (time(9, 0), 4)):
            with self.subTest(start=start):
                other = AppointmentFactory(date=FREE_MONDAY, time=start, slot_count=slots, confirmed=True)

                message = self.send_link()

                self.assertIn("Questo orario è già occupato da un'altra prenotazione.", message)
                self.assertEqual(self.lead.status, 'lead')
                self.assertEqual(mail.outbox, [])
                other.delete()

    def test_adjacent_bookings_do_not_block(self):
        for start in (time(9, 30), time(11, 0)):
            AppointmentFactory(date=FREE_MONDAY, time=start, confirmed=True)

        self.assertIn('Link di pagamento inviato', self.send_link())

        self.assertEqual(self.lead.status, 'pending')
