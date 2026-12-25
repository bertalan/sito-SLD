"""
Ricariche, doppi clic, guasti e concorrenza nel ritorno da PayPal:
una sola conferma, una sola email, nessun pagamento perso.
"""
import io
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager, suppress
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch

import requests
from django.core import mail
from django.db import OperationalError, connection, transaction
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from booking.models import Appointment
from tests.factories import AppointmentAttachmentFactory, AppointmentFactory
from tests.paypal import PAYER_EMAIL, LivePaymentMixin, LivePaymentTestCase, live_payments, paypal_error


def age(appointment):
    """Porta la prenotazione oltre i 30 minuti della pulizia."""
    long_ago = timezone.now() - timedelta(hours=2)
    Appointment.objects.filter(pk=appointment.pk).update(created_at=long_ago, updated_at=long_ago)


class RetryTestCase(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        self.appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(self.appointment)

    def setUpBooking(self, replays):
        mail.outbox.clear()
        self.paypal.replays = replays
        self.appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(self.appointment)

    def update_booking(self, **fields):
        Appointment.objects.filter(pk=self.appointment.pk).update(**fields)

    def assert_confirmed_once(self, response):
        self.assertIn('/prenota/success/?token=', response.get('Location', ''))
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, 'confirmed')
        self.assertEqual(self.appointment.amount_paid, Decimal('60.00'))
        self.assertEqual(len(self.confirmations), 2)  # cliente e studio

    def assert_uncertain(self, response):
        """Resta sull'URL di ritorno, così la ricarica riprova."""
        self.assertContains(response, 'IN VERIFICA')
        self.assertContains(response, f'contatta lo studio indicando la prenotazione n. {self.appointment.pk}')
        self.assertNotContains(response, 'annullat')
        self.assertIn('no-store', response['Cache-Control'])


class ReloadTest(RetryTestCase):

    def test_reload_after_success_does_nothing_twice(self):
        self.return_from_paypal(self.appointment)

        self.assert_confirmed_once(self.return_from_paypal(self.appointment))
        self.assertEqual(len(self.paypal.captures), 1)

    def test_reload_of_a_completed_consultation(self):
        self.update_booking(status='completed', amount_paid=60)

        response = self.return_from_paypal(self.appointment)

        self.assertIn('/prenota/success/?token=', response.get('Location', ''))
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.status, 'completed')
        self.assertEqual(self.paypal.calls, [])

    def test_collected_but_answer_lost_is_recovered(self):
        for replays in (True, False):
            with self.subTest(replays=replays):
                self.setUpBooking(replays)
                self.paypal.fail_capture(requests.ReadTimeout('timeout'), collected=True)

                self.assert_uncertain(self.return_from_paypal(self.appointment))
                self.assertEqual(self.confirmations, [])

                self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    def test_collected_but_not_saved_is_recovered(self):
        for replays in (True, False):
            with self.subTest(replays=replays):
                self.setUpBooking(replays)
                with self.database_down_after_capture():
                    self.assert_uncertain(self.return_from_paypal(self.appointment))
                self.assertEqual(self.confirmations, [])

                self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    @contextmanager
    def database_down_after_capture(self):
        already_captured = len(self.paypal.captures)

        def refuse_writes(execute, sql, params, many, context):
            if len(self.paypal.captures) > already_captured and sql.startswith('UPDATE'):
                raise OperationalError('server closed the connection unexpectedly')
            return execute(sql, params, many, context)

        with connection.execute_wrapper(refuse_writes):
            yield

    def test_capture_never_arrived_is_retried(self):
        for failure in (requests.ConnectionError('rete assente'),
                        paypal_error(500, 'INTERNAL_SERVER_ERROR', 'INTERNAL_SERVICE_ERROR')):
            with self.subTest(failure=failure):
                self.setUpBooking(replays=True)
                self.paypal.fail_capture(failure)

                self.assert_uncertain(self.return_from_paypal(self.appointment))
                self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    def refuse(self, issue, **kwargs):
        self.paypal.fail_capture(paypal_error(422, 'UNPROCESSABLE_ENTITY', issue), **kwargs)

    def test_refused_payment_can_be_retried(self):
        """Rifiuti che escludono l'incasso: niente dubbi e niente avvisi."""
        for issue in (
            'INSTRUMENT_DECLINED', 'ORDER_NOT_APPROVED', 'PAYMENT_DENIED', 'PAYER_ACTION_REQUIRED',
            'PAYEE_BLOCKED_TRANSACTION', 'TRANSACTION_RECEIVING_LIMIT_EXCEEDED', 'NOT_ENABLED_FOR_CARD_PROCESSING',
        ):
            with self.subTest(issue):
                self.setUpBooking(replays=True)
                self.refuse(issue)

                response = self.return_from_paypal(self.appointment)

                self.assertRedirects(response, '/prenota/cancel/')
                self.assert_not_confirmed(self.appointment, response)
                self.assertEqual(self.alerts, [])
                self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    def test_order_unknown_to_paypal_was_not_collected(self):
        for issue in ('INVALID_RESOURCE_ID', None):  # PayPal risponde in entrambi i modi
            with self.subTest(issue):
                self.setUpBooking(replays=True)
                self.paypal.fail_capture(paypal_error(404, 'RESOURCE_NOT_FOUND', issue))

                response = self.return_from_paypal(self.appointment)

                self.assertRedirects(response, '/prenota/cancel/')
                self.assert_not_confirmed(self.appointment, response)
                self.assertEqual(self.alerts, [])

    def test_404_not_written_by_paypal_is_uncertain(self):
        page = requests.Response()
        page.status_code, page._content = 404, b'<html>Not Found</html>'
        self.paypal.fail_capture(page, collected=True)

        self.assert_uncertain(self.return_from_paypal(self.appointment))
        self.assertEqual(len(self.alerts), 1)
        self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    # 422 che non escludono l'incasso; l'ultimo sta per un codice mai visto
    AMBIGUOUS = ('ORDER_COMPLETION_IN_PROGRESS', 'AUTO_CAPTURE_ENABLED', 'ORDER_ALREADY_CAPTURED',
                 'DUPLICATE_INVOICE_ID', 'NEW_ISSUE')

    def test_ambiguous_refusal_with_the_money_taken_is_confirmed(self):
        for issue in self.AMBIGUOUS:
            with self.subTest(issue):
                self.setUpBooking(replays=True)
                self.refuse(issue, collected=True)

                self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    def test_ambiguous_refusal_without_a_visible_capture_is_uncertain(self):
        for issue in self.AMBIGUOUS:
            with self.subTest(issue):
                self.setUpBooking(replays=True)
                self.refuse(issue)

                self.assert_uncertain(self.return_from_paypal(self.appointment))
                self.assertEqual(len(self.alerts), 1)
                self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    def test_answer_without_amounts_is_completed_by_reading_the_order(self):
        self.paypal.minimal = True

        self.assert_confirmed_once(self.return_from_paypal(self.appointment))

    def test_same_order_same_request_id(self):
        self.paypal.fail_capture(requests.ReadTimeout('timeout'))
        self.return_from_paypal(self.appointment)
        self.return_from_paypal(self.appointment)
        other = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(other)
        self.return_from_paypal(other)

        first, retry, another = self.paypal.request_ids
        self.assertTrue(first)
        self.assertEqual(first, retry)
        self.assertNotEqual(first, another)

    def test_request_beaten_by_its_twin_shows_success(self):
        """Doppio clic: PayPal rifiuta il secondo mentre il primo conferma."""
        self.paypal.during_capture = lambda: self.update_booking(status='confirmed', amount_paid=60)
        self.paypal.fail_capture(paypal_error(409, 'RESOURCE_CONFLICT', 'PREVIOUS_REQUEST_IN_PROGRESS'))

        response = self.return_from_paypal(self.appointment)

        self.assertIn('/prenota/success/?token=', response.get('Location', ''))
        self.assertEqual(self.confirmations, [])


class TwinRequestTest(RetryTestCase):

    def test_second_click_refused_while_the_first_is_collecting(self):
        """PayPal risponde 409 PREVIOUS_REQUEST_IN_PROGRESS al secondo clic."""
        self.paypal.conflicts = True
        second = []

        def click_again():
            self.paypal.during_capture = None
            second.append(self.return_from_paypal(self.appointment))

        self.paypal.during_capture = click_again

        first = self.return_from_paypal(self.appointment)

        self.assertTrue(self.paypal.conflict_answered.is_set())
        self.assert_uncertain(second[0])
        self.assert_confirmed_once(first)
        self.assert_confirmed_once(self.return_from_paypal(self.appointment))
        self.assertEqual(self.alerts, [])


class ChangedMeanwhileTest(RetryTestCase):
    """Lo studio o la pulizia intervengono prima o durante il pagamento."""

    def assert_studio_must_refund(self, response):
        self.assert_not_confirmed(self.appointment, response, status='cancelled')
        self.assertContains(response, 'contatta lo studio')
        self.assertEqual(self.appointment.amount_paid, Decimal('60.00'))
        self.assertTrue(self.appointment.can_refund)

    def test_cancelled_booking_is_not_charged(self):
        self.update_booking(status='cancelled')

        response = self.return_from_paypal(self.appointment)

        self.assertRedirects(response, '/prenota/cancel/')
        self.assert_not_confirmed(self.appointment, response, status='cancelled')
        self.assertEqual(self.paypal.captures, [])

    def test_cancelled_during_the_capture(self):
        self.paypal.during_capture = lambda: self.update_booking(status='cancelled')

        self.assert_studio_must_refund(self.return_from_paypal(self.appointment))

    def test_cancelled_after_a_lost_answer(self):
        self.paypal.fail_capture(requests.ReadTimeout('timeout'), collected=True)
        self.return_from_paypal(self.appointment)
        self.update_booking(status='cancelled')

        self.assert_studio_must_refund(self.return_from_paypal(self.appointment))

    def test_cancelled_and_refunded_stays_cancelled(self):
        refunded = AppointmentFactory(refunded=True)

        response = self.return_from_paypal(refunded)

        self.assert_not_confirmed(refunded, response, status='cancelled')
        self.assertEqual(self.paypal.calls, [])

    def test_old_booking_is_not_cleaned_up_during_the_capture(self):
        AppointmentAttachmentFactory(appointment=self.appointment)
        age(self.appointment)
        self.paypal.during_capture = lambda: self.checkout('paypal')

        self.assert_confirmed_once(self.return_from_paypal(self.appointment))
        self.assertEqual(self.appointment.attachments.count(), 1)

    def test_reopening_the_payment_link_keeps_the_collected_order(self):
        """
        Link aperto in due schede: una crea un altro ordine mentre la prenotazione
        viene confermata, o incassata ma da verificare.
        """
        meanwhile = {
            'confermata': {'status': 'confirmed'},
            'da verificare': {'amount_paid': Decimal('59.99')},
        }
        for name, fields in meanwhile.items():
            with self.subTest(name):
                self.setUpBooking(replays=True)
                order = self.appointment.paypal_payment_id
                link = self.appointment.get_payment_link_url()
                self.paypal.during_create = lambda: self.update_booking(**fields)

                response = self.client.post(link)

                self.assertContains(response, 'già stato pagato')
                self.appointment.refresh_from_db()
                self.assertEqual(self.appointment.paypal_payment_id, order)
                for field, value in fields.items():
                    self.assertEqual(getattr(self.appointment, field), value)

    def test_booking_deleted_during_the_capture(self):
        self.paypal.during_capture = lambda: Appointment.objects.all().delete()

        with self.assertLogs('booking', 'ERROR') as logs:
            response = self.return_from_paypal(self.appointment)

        self.assertContains(response, 'contatta lo studio')
        self.assertIn(self.appointment.paypal_payment_id, ' '.join(logs.output))
        self.assertEqual(self.confirmations, [])

    def test_unknown_booking_is_not_told_that_the_payment_is_cancelled(self):
        """Può essere scaduta dopo un incasso di cui si è persa la risposta."""
        Appointment.objects.all().delete()

        response = self.return_from_paypal(self.appointment)

        self.assertContains(response, 'contatta lo studio')
        self.assertNotContains(response, 'annullat')


class LogsTest(RetryTestCase):

    def test_errors_are_logged_without_personal_data(self):
        failures = {
            'incerto': paypal_error(500, 'INTERNAL_SERVER_ERROR', 'INTERNAL_SERVICE_ERROR'),
            'rifiutato': paypal_error(422, 'UNPROCESSABLE_ENTITY', 'INSTRUMENT_DECLINED'),
        }
        for name, failure in failures.items():
            with self.subTest(name), self.assertLogs('booking', 'ERROR') as logs:
                self.paypal.fail_capture(failure)
                self.return_from_paypal(self.appointment)

            lines = ' '.join(logs.output)
            self.assertIn(failure.json()['details'][0]['issue'], lines)
            self.assertIn(failure.json()['debug_id'], lines)
            self.assertNotIn(PAYER_EMAIL, lines)

    def test_nothing_is_printed(self):
        with patch('sys.stderr', io.StringIO()) as stderr, patch('sys.stdout', io.StringIO()) as stdout:
            self.return_from_paypal(self.appointment)

        self.assertEqual(stderr.getvalue() + stdout.getvalue(), '')


@skipUnlessDBFeature('has_select_for_update')
@live_payments
class ConcurrencyTest(LivePaymentMixin, TransactionTestCase):
    """Due connessioni vere in due thread: solo su PostgreSQL."""
    # Il sito predefinito nasce con le migrazioni, che questi test cancellano
    serialized_rollback = True

    def setUp(self):
        super().setUp()
        pool = ThreadPoolExecutor(2)
        self.addCleanup(pool.shutdown)
        self.pool = pool

    def in_thread(self, function, *args):
        def run():
            try:
                return function(*args)
            finally:
                connection.close()
        return self.pool.submit(run)

    def test_double_click_confirms_and_notifies_once(self):
        for replays in (True, False):
            with self.subTest(replays=replays):
                mail.outbox.clear()
                appointment = AppointmentFactory(paypal_pending=True)
                self.paypal.add_order(appointment)
                self.paypal.replays = replays
                # Nessuna richiesta va avanti finché non sono entrambe alla cattura
                self.paypal.during_capture = Barrier(2, timeout=10).wait

                clicks = [self.in_thread(self.return_from_paypal, appointment) for _ in range(2)]

                for click in clicks:
                    response = click.result(timeout=30)
                    self.assertIn('/prenota/success/?token=', response.get('Location', ''))
                appointment.refresh_from_db()
                self.assertEqual(appointment.status, 'confirmed')
                self.assertEqual(appointment.amount_paid, Decimal('60.00'))
                self.assertEqual(len(mail.outbox), 2)  # cliente e studio, una volta

    def test_paypal_refuses_the_twin_request(self):
        appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(appointment)
        self.paypal.conflicts = True
        # La prima cattura finisce solo dopo che la seconda ha ricevuto il 409
        self.paypal.during_capture = lambda: self.paypal.conflict_answered.wait(10)

        clicks = [self.in_thread(self.return_from_paypal, appointment) for _ in range(2)]
        responses = [click.result(timeout=30) for click in clicks]

        self.assertTrue(self.paypal.conflict_answered.is_set())
        succeeded = [r for r in responses if '/prenota/success/?token=' in r.get('Location', '')]
        self.assertGreaterEqual(len(succeeded), 1)
        for response in responses:
            if response not in succeeded:
                self.assertContains(response, 'IN VERIFICA')
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'confirmed')
        self.assertEqual(appointment.amount_paid, Decimal('60.00'))
        self.assertEqual(len(self.confirmations), 2)
        self.assertEqual(self.alerts, [])

    def test_cleanup_spares_a_booking_whose_capture_is_starting(self):
        appointment = AppointmentFactory(paypal_pending=True)
        age(appointment)

        with transaction.atomic():
            # Come fa paypal_execute appena prima di chiamare PayPal
            Appointment.objects.select_for_update().get(pk=appointment.pk).save(update_fields=['updated_at'])
            other_customer = self.in_thread(self.checkout, 'paypal')
            with suppress(TimeoutError):
                other_customer.result(timeout=2)
        other_customer.result(timeout=30)

        self.assertTrue(Appointment.objects.filter(pk=appointment.pk).exists())
