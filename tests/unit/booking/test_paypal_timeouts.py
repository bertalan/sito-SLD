"""
Quanto il sito aspetta PayPal: poco prima del pagamento, a lungo quando incassa.
"""
import time
from unittest.mock import patch

from booking.payment_service import RealPayPalProvider
from tests.factories import AppointmentFactory
from tests.paypal import LivePaymentTestCase


class Clock:
    """Orologio dei test: avanza solo quando PayPal fa aspettare."""

    def __init__(self):
        self.now = 1000.0
        self.time = time.time

    def monotonic(self):
        return self.now


class TimeoutTest(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        self.provider = RealPayPalProvider()
        self.provider.time = self.clock = Clock()
        self.waits = []  # (collegamento, risposta) concessi a ogni chiamata
        self.token_takes = None  # secondi; None: tutto il tempo concesso
        for name in ('post', 'get'):
            http = patch(f'requests.{name}', self.slow(getattr(self.paypal, name)))
            http.start()
            self.addCleanup(http.stop)

    def slow(self, answer):
        def call(url, *, timeout, **kwargs):
            # Un numero solo vale sia per il collegamento sia per la risposta
            wait = timeout if isinstance(timeout, tuple) else (timeout, timeout)
            self.waits.append(wait)
            taken = self.token_takes if url.endswith('/token') else None
            self.clock.now += sum(wait) if taken is None else taken
            return answer(url, **kwargs)
        return call

    def create(self):
        return self.provider.create_payment(
            self.client.get('/').wsgi_request, AppointmentFactory(payment_method='paypal'), {'date': '2098-01-06'})

    def test_customer_waits_ten_seconds_at_most(self):
        start = self.clock.now

        self.create()

        self.assertLessEqual(self.clock.now - start, 10)

    def test_time_saved_on_the_token_goes_to_the_order(self):
        self.token_takes = 1

        self.assertTrue(self.create().success)

        self.assertGreaterEqual(sum(self.waits[1]), 7)

    def test_collecting_waits_longer(self):
        """Un'attesa interrotta qui vuol dire non sapere se il denaro è stato preso."""
        appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(appointment)
        self.paypal.minimal = True  # dopo la cattura il sito rilegge l'ordine

        self.assertTrue(self.provider.execute_payment(None, appointment).success)

        _token, capture, order = self.waits
        for connection, answer in (capture, order):
            self.assertLessEqual(connection, 5)
            self.assertGreaterEqual(answer, 30)
