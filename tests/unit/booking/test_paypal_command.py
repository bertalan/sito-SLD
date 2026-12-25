"""
manage.py test_paypal: PayPal accetta le credenziali del sito?
"""
import io
import logging

import requests
from django.core.management import CommandError, call_command
from django.test import override_settings

from tests.paypal import API, LivePaymentTestCase, paypal_error


class PayPalCommandTest(LivePaymentTestCase):

    def run_command(self):
        """Il messaggio mostrato e se il comando è riuscito, verificando che non sveli segreti."""
        out = io.StringIO()
        with self.assertLogs('booking', 'DEBUG') as logs:
            logging.getLogger('booking').debug('assertLogs pretende almeno una riga')
            try:
                call_command('test_paypal', stdout=out)
                message, accepted = out.getvalue(), True
            except CommandError as e:
                message, accepted = str(e), False
        for secret in ('test-client', 'test-secret', 'A21AAtest'):
            self.assertNotIn(secret, message + out.getvalue() + ''.join(logs.output))
        return message, accepted

    def test_accepted(self):
        message, accepted = self.run_command()

        self.assertTrue(accepted)
        self.assertIn('accettate', message)
        self.assertIn('sandbox', message)
        self.assertEqual(self.paypal.calls, [('POST', f'{API}/v1/oauth2/token')])

    def test_refused_or_unreachable(self):
        for failure, text in (
            (paypal_error(401, 'invalid_client', 'Client Authentication failed'), 'credenziali PayPal non sono valide'),
            (paypal_error(503, 'SERVICE_UNAVAILABLE', 'INTERNAL_SERVICE_ERROR'), 'in questo momento non funziona'),
            (requests.ConnectTimeout('timed out'), 'non risponde'),
            (requests.ConnectionError('HTTPSConnectionPool'), 'non risponde'),
            (UnicodeEncodeError('latin-1', 'test-secret“', 11, 12, 'x'), 'UnicodeEncodeError'),
        ):
            with self.subTest(text=text):
                self.paypal.refuse_access = failure

                message, accepted = self.run_command()

                self.assertFalse(accepted)
                self.assertIn(text, message)

    def test_nothing_to_check(self):
        """Non verificato non vuol dire riuscito."""
        for settings, text in (
            ({'PAYPAL_MODE': 'off'}, 'PayPal è spento'),
            ({'PAYMENT_MODE': 'demo'}, 'modalità demo'),
            ({'PAYPAL_CLIENT_ID': ''}, 'PAYPAL_CLIENT_ID'),
            ({'PAYPAL_CLIENT_SECRET': ''}, 'PAYPAL_CLIENT_SECRET'),
        ):
            with self.subTest(text=text), override_settings(**settings):
                message, accepted = self.run_command()

                self.assertFalse(accepted)
                self.assertIn(text, message)
                self.assertEqual(self.paypal.calls, [])
