"""
Ritorno da PayPal: cattura dell'ordine e conferma della prenotazione.
"""
import smtplib
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.test import override_settings
from django.utils import timezone
from django.utils.html import escape

from booking.models import Appointment
from tests.factories import STUDIO_INBOX, AppointmentFactory
from tests.paypal import PAYER_EMAIL, LivePaymentTestCase, PaymentTestCase


class OrderOwnershipTest(LivePaymentTestCase):
    """Si incassa solo l'ordine creato per quella prenotazione."""

    def setUp(self):
        super().setUp()
        self.appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(self.appointment)

    def assert_refused(self, response, appointment=None):
        self.assert_not_confirmed(appointment or self.appointment, response)
        self.assertEqual(self.paypal.calls, [])

    def test_order_of_another_booking_is_refused(self):
        other = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(other)

        self.assert_refused(self.return_from_paypal(self.appointment, token=other.paypal_payment_id))

    def test_missing_or_empty_order_is_refused(self):
        without_token = self.client.get('/prenota/paypal/execute/', {'appointment_id': self.appointment.pk})
        self.assert_refused(without_token)
        self.assert_refused(self.return_from_paypal(self.appointment, token=''))

    def test_booking_without_order_is_refused(self):
        unpaid = AppointmentFactory(payment_method='paypal')

        self.assert_refused(self.return_from_paypal(unpaid), unpaid)

    def test_booking_switched_to_stripe_is_refused(self):
        self.appointment.payment_method = 'stripe'
        self.appointment.save()

        self.assert_refused(self.return_from_paypal(self.appointment))

    def test_unknown_and_foreign_bookings_get_the_same_answer(self):
        foreign = self.return_from_paypal(self.appointment, token='ALTRO')
        self.assert_refused(foreign)

        for pk in (self.appointment.pk + 1, 'abc', ''):
            with self.subTest(pk=pk):
                response = self.return_from_paypal(self.appointment, appointment_id=pk)
                self.assert_refused(response)
                self.assertEqual(response.status_code, foreign.status_code)
                self.assertEqual(response.get('Location'), foreign.get('Location'))
                self.assertEqual(self.page(response), self.page(foreign))

    def page(self, response):
        """Contenuto senza l'URL richiesto, che meta tag e JSON-LD ripetono."""
        query = response.request['QUERY_STRING']
        content = response.content.decode()
        for form in (escape(query), query.replace('&', '\\u0026'), query):
            content = content.replace(form, '')
        return content

    def test_capture_answer_about_another_booking_does_not_confirm(self):
        order = self.paypal.orders[self.appointment.paypal_payment_id]
        order['purchase_units'][0]['reference_id'] = str(self.appointment.pk + 1)

        response = self.return_from_paypal(self.appointment)

        self.assertEqual(len(self.paypal.captures), 1)
        self.assert_not_confirmed(self.appointment, response)
        self.assertContains(response, 'contatta lo studio')


@override_settings(PAYMENT_MODE='demo')
class DemoOrderOwnershipTest(PaymentTestCase):

    def test_order_must_match_in_demo_mode_too(self):
        appointment = AppointmentFactory(paypal_pending=True)

        self.assert_not_confirmed(appointment, self.return_from_paypal(appointment, token='ALTRO'))


class ConfirmationEmailTest(LivePaymentTestCase):
    """Un pagamento riuscito avvisa cliente e studio; l'email non decide l'esito."""

    def assert_success(self, appointment, response):
        self.assertRedirects(response, response.url)
        self.assertIn('/prenota/success/?token=', response.url)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')

    def test_whole_journey_from_form_to_emails(self):
        approval_url = self.checkout('paypal', consultation_type='video')
        self.assertIn('sandbox.paypal.com/checkoutnow', approval_url)
        appointment = Appointment.objects.get()
        self.paypal.approve(appointment.paypal_payment_id)

        response = self.return_from_paypal(appointment)

        self.assert_success(appointment, response)
        to_client, to_studio = mail.outbox
        self.assertEqual(to_client.to, [appointment.email])
        self.assertIn(appointment.jitsi_url, to_client.body)
        self.assertEqual(to_studio.to, [STUDIO_INBOX])

    def test_mail_server_down_does_not_undo_the_payment(self):
        appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(appointment)

        with patch('django.core.mail.EmailMultiAlternatives.send', side_effect=smtplib.SMTPServerDisconnected):
            response = self.return_from_paypal(appointment)

        self.assert_success(appointment, response)

    def test_error_while_preparing_the_email_does_not_undo_the_payment(self):
        appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(appointment)

        with patch('booking.email_service.generate_ical', side_effect=ValueError):
            response = self.return_from_paypal(appointment)

        self.assert_success(appointment, response)


class CollectedAmountTest(LivePaymentTestCase):
    """Fa fede l'importo incassato da PayPal, non quello previsto."""

    def pay(self, *, value='60.00', currency='EUR'):
        self.appointment = AppointmentFactory(paypal_pending=True)
        order = self.paypal.add_order(self.appointment)
        order['purchase_units'][0]['amount'] = {'currency_code': currency, 'value': value}
        response = self.return_from_paypal(self.appointment)
        self.appointment.refresh_from_db()
        return response

    def assert_needs_the_studio(self, response, amount):
        """Denaro preso ma prenotazione non confermabile da sola."""
        self.assert_not_confirmed(self.appointment, response)
        self.assertEqual(self.appointment.amount_paid, Decimal(amount))
        self.assertContains(response, f'contatta lo studio indicando la prenotazione n. {self.appointment.pk}')
        self.assertNotContains(response, 'annullat')

    def test_exact_amount_is_confirmed(self):
        response = self.pay()

        self.assertIn('/prenota/success/?token=', response.url)
        self.assertEqual(self.appointment.status, 'confirmed')
        self.assertEqual(self.appointment.amount_paid, Decimal('60.00'))

    def test_wrong_amount_or_currency_is_recorded_but_not_confirmed(self):
        for value, currency in (('59.99', 'EUR'), ('120.00', 'EUR'), ('60.00', 'USD')):
            with self.subTest(value=value, currency=currency):
                with self.assertLogs('booking', 'ERROR') as logs:
                    response = self.pay(value=value, currency=currency)

                self.assert_needs_the_studio(response, value)
                line = ' '.join(logs.output)
                self.assertIn(f"{value.replace('.', ',')} {currency}", line)
                for personal in (self.appointment.email, self.appointment.last_name, PAYER_EMAIL):
                    self.assertNotIn(personal, line)

    def test_capture_under_review_by_paypal_is_not_confirmed(self):
        self.paypal.capture_status = 'PENDING'

        self.assert_needs_the_studio(self.pay(), '60.00')

    def test_declined_capture_takes_no_money(self):
        self.paypal.capture_status = 'DECLINED'

        response = self.pay()

        self.assert_not_confirmed(self.appointment, response)
        self.assertEqual(self.appointment.amount_paid, 0)
        self.assertRedirects(response, '/prenota/cancel/')

    def test_reload_after_a_mismatch_keeps_the_same_answer(self):
        self.pay(value='59.99')

        response = self.return_from_paypal(self.appointment)

        self.assert_needs_the_studio(response, '59.99')
        self.assertEqual(len(self.paypal.captures), 1)

    def test_collected_money_survives_the_cleanup_of_abandoned_bookings(self):
        self.pay(value='59.99')
        abandoned = AppointmentFactory(paypal_pending=True)
        long_ago = timezone.now() - timedelta(hours=2)
        Appointment.objects.update(created_at=long_ago, updated_at=long_ago)

        self.checkout('paypal')

        self.assertTrue(Appointment.objects.filter(pk=self.appointment.pk).exists())
        self.assertFalse(Appointment.objects.filter(pk=abandoned.pk).exists())

    def test_collected_booking_cannot_be_paid_again_from_the_link(self):
        self.pay(value='59.99')
        link = self.appointment.get_payment_link_url()

        self.assertFalse(self.appointment.can_send_payment_link)
        for response in (self.client.get(link), self.client.post(link)):
            self.assertContains(response, 'già stato pagato')
        self.assertEqual(len(self.paypal.orders), 1)
