"""
Il pagamento non parte per un errore del fornitore: il cliente non vede errori
tecnici, la richiesta resta come lead e su disco non restano file di nessuno.
"""
from datetime import timedelta
from unittest.mock import patch

import requests
import stripe
from django.core import mail
from django.db import DatabaseError
from django.utils import timezone

from booking.models import Appointment, AppointmentAttachment
from tests.factories import AppointmentAttachmentFactory, AppointmentFactory
from tests.paypal import paypal_error
from tests.stripe import active_stripe
from tests.unit.booking.test_leads import LeadTestCase

BAD_CREDENTIALS = paypal_error(401, 'invalid_client', 'Client Authentication failed')
PAYPAL_DOWN = paypal_error(503, 'SERVICE_UNAVAILABLE', 'INTERNAL_SERVICE_ERROR')
BAD_ORDER = paypal_error(422, 'UNPROCESSABLE_ENTITY', 'CURRENCY_NOT_SUPPORTED')
NO_NETWORK = requests.ConnectionError('HTTPSConnectionPool(host=api-m.paypal.com)')
NO_ANSWER = requests.ReadTimeout('Read timed out')

# Parti delle risposte qui sopra che nessuno deve leggere
TECHNICAL = ('invalid_client', 'SERVICE_UNAVAILABLE', 'CURRENCY_NOT_SUPPORTED', 'debug_id',
             'HTTPSConnectionPool', 'timed out', 'test-secret', 'sk_test')


class ProviderFailureTest(LeadTestCase):

    def assert_kept_as_lead(self, response, reason):
        self.assert_received(response)
        [lead] = Appointment.objects.all()
        self.assertEqual((lead.status, lead.amount_paid), ('lead', 0))
        self.assertEqual([a.original_filename for a in lead.attachments.all()], ['contratto.pdf'])
        [email] = mail.outbox
        self.assertIn(reason, email.body)
        for text in TECHNICAL:
            self.assertNotIn(text, email.body)

    def test_paypal(self):
        for step, failure, reason in (
            ('refuse_access', BAD_CREDENTIALS, 'le credenziali PayPal non sono valide'),
            ('refuse_access', PAYPAL_DOWN, 'PayPal in questo momento non funziona'),
            ('refuse_access', NO_NETWORK, 'il sito non riesce a collegarsi a PayPal'),
            ('refuse_order', PAYPAL_DOWN, 'PayPal in questo momento non funziona'),
            ('refuse_order', BAD_ORDER, 'PayPal non ha accettato la richiesta di pagamento'),
            ('refuse_order', NO_ANSWER, 'il sito non riesce a collegarsi a PayPal'),
        ):
            with self.subTest(step=step, failure=failure):
                Appointment.objects.all().delete()
                mail.outbox.clear()
                self.paypal.refuse_access = self.paypal.refuse_order = None
                setattr(self.paypal, step, failure)

                response = self.book(payment_method='paypal', files=['contratto.pdf'])

                self.assert_kept_as_lead(response, reason)

    @active_stripe
    def test_stripe(self):
        for failure, reason in (
            (stripe.error.AuthenticationError('Invalid API Key provided: sk_test_1'),
             'le credenziali Stripe non sono valide'),
            (stripe.error.APIConnectionError('HTTPSConnectionPool'),
             'il sito non riesce a collegarsi a Stripe'),
            (stripe.error.InvalidRequestError('CURRENCY_NOT_SUPPORTED', 'currency'),
             'Stripe non ha accettato la richiesta di pagamento'),
        ):
            with self.subTest(failure=type(failure)):
                Appointment.objects.all().delete()
                mail.outbox.clear()

                with patch('stripe.checkout.Session.create', side_effect=failure):
                    response = self.book(payment_method='stripe', files=['contratto.pdf'])

                self.assert_kept_as_lead(response, reason)

    def test_unexpected_error(self):
        with patch('booking.payment_service.RealPayPalProvider.create_payment',
                   side_effect=RuntimeError('test-secret')), self.assertLogs('booking', 'ERROR') as logs:
            response = self.book(payment_method='paypal', files=['contratto.pdf'])

        self.assert_kept_as_lead(response, 'errore imprevisto del sito')
        self.assertNotIn('test-secret', ''.join(logs.output))

    def test_booking_confirmed_meanwhile_is_not_turned_into_a_lead(self):
        """Lo studio la conferma a mano mentre il sito aspetta PayPal."""
        self.paypal.refuse_order = PAYPAL_DOWN
        self.paypal.during_create = lambda: Appointment.objects.update(status='confirmed')

        response = self.book(payment_method='paypal')

        self.assertEqual(response.status_code, 500)
        self.assertEqual(Appointment.objects.get().status, 'confirmed')


class CheckoutErrorTest(LeadTestCase):

    def assert_generic_error(self, response):
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {'error': (
            'Non siamo riusciti a registrare la richiesta e non ti è stato addebitato nulla. Riprova tra '
            'qualche minuto oppure chiama lo studio: i recapiti sono nella pagina Contatti.')})
        self.assertEqual(mail.outbox, [])

    def test_missing_or_malformed_data(self):
        for body in ('{', '[]', '{}', '{"payment_method": "paypal", "slot_count": "due"}',
                     '{"payment_method": "paypal", "date": "2098-01-06", "time": "ore dieci"}'):
            with self.subTest(body=body):
                response = self.client.post('/prenota/checkout/', body, content_type='application/json')

                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {'error': (
                    'I dati della prenotazione sono incompleti o non validi. Ricarica la pagina e riprova.')})

    def test_database_error_is_not_shown(self):
        with patch.object(Appointment, 'save', side_effect=DatabaseError('anna@example.com')), \
                self.assertLogs('booking', 'ERROR') as logs:
            response = self.book(payment_method='paypal')

        self.assert_generic_error(response)
        self.assertNotIn('anna@example.com', ''.join(logs.output))

    def test_failed_request_deletes_only_its_own_files(self):
        other = AppointmentAttachmentFactory(original_filename='uno.pdf')
        create, created = AppointmentAttachment.objects.create, []

        def full_disk(**fields):
            if created:
                raise OSError('No space left on device')
            created.append(create(**fields))
            return created[0]

        with patch.object(AppointmentAttachment.objects, 'create', side_effect=full_disk), \
                self.captureOnCommitCallbacks(execute=True):
            response = self.book(payment_method='paypal', files=['uno.pdf', 'due.pdf'])

        self.assert_generic_error(response)
        self.assertEqual([a.pk for a in Appointment.objects.all()], [other.appointment.pk])
        self.assertFalse(other.file.storage.exists(created[0].file.name))
        self.assertTrue(other.file.storage.exists(other.file.name))
        self.assertEqual(self.paypal.calls, [])

    def test_abandoned_bookings_take_their_files_with_them(self):
        abandoned = AppointmentAttachmentFactory(appointment__paypal_pending=True)
        lead = AppointmentAttachmentFactory(appointment__lead=True)
        Appointment.objects.update(updated_at=timezone.now() - timedelta(hours=2))

        with self.captureOnCommitCallbacks(execute=True):
            self.book(payment_method='paypal')

        self.assertFalse(AppointmentAttachment.objects.filter(pk=abandoned.pk).exists())
        self.assertFalse(abandoned.file.storage.exists(abandoned.file.name))
        self.assertTrue(lead.file.storage.exists(lead.file.name))


class PaymentLinkFailureTest(LeadTestCase):

    def test_customer_can_pay_later_with_the_same_link(self):
        appointment = AppointmentFactory(paypal_pending=True)
        link = appointment.get_payment_link_url()
        self.paypal.refuse_access = BAD_CREDENTIALS

        response = self.client.post(link)

        self.assertContains(response, 'PAGAMENTO NON DISPONIBILE')
        self.assertContains(response, 'id="recapiti-studio"')
        for text in ('invalid_client', 'credenziali'):
            self.assertNotContains(response, text)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'pending')

        self.paypal.refuse_access = None
        self.assertIn('paypal.com', self.client.post(link)['Location'])

    def test_paid_in_another_tab_meanwhile(self):
        appointment = AppointmentFactory(paypal_pending=True)
        link = appointment.get_payment_link_url()
        self.paypal.during_create = lambda: Appointment.objects.update(status='confirmed')

        self.assertContains(self.client.post(link), 'è già stato pagato')
