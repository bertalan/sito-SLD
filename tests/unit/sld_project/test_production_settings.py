"""
Impostazioni di produzione: una variabile dimenticata nel .env si deve notare subito.
"""
import os
import subprocess
import sys

from django.conf import settings
from django.core.checks import run_checks
from django.test import SimpleTestCase, override_settings

PRODUCTION = {
    'DJANGO_SETTINGS_MODULE': 'sld_project.settings.production',
    'DATABASE_URL': 'sqlite://:memory:',
    'SECRET_KEY': 'x' * 60,
    'PAYMENT_MODE': 'live',
}


def load_production(expression='', **env):
    """
    Carica le impostazioni di produzione in un processo a parte.

    Le variabili da provare come mancanti vanno passate vuote: così un eventuale
    .env nella cartella del progetto non le riempie.
    """
    return subprocess.run(
        [sys.executable, '-c', f'from django.conf import settings; settings.DEBUG; print({expression})'],
        cwd=settings.BASE_DIR, env={**os.environ, **PRODUCTION, **env}, capture_output=True, text=True)


class PaymentModeTest(SimpleTestCase):
    """In demo si conferma senza incassare: in produzione va scelta, non può capitare."""

    def test_missing_or_misspelled_mode_stops_the_site(self):
        for mode in ('', 'dmeo'):
            with self.subTest(mode=mode):
                result = load_production(PAYMENT_MODE=mode)

                self.assertNotEqual(result.returncode, 0)
                self.assertIn('PAYMENT_MODE', result.stderr)

    def test_chosen_mode_is_used(self):
        for mode, expected in (('live', 'live'), ('demo', 'demo'), (' Live ', 'live')):
            with self.subTest(mode=mode):
                result = load_production('settings.PAYMENT_MODE', PAYMENT_MODE=mode)

                self.assertEqual(result.stdout.strip(), expected, result.stderr)


class ProviderModeTest(SimpleTestCase):

    def test_provider_is_off_until_it_is_chosen(self):
        result = load_production(
            'settings.STRIPE_MODE, settings.PAYPAL_MODE', STRIPE_MODE='', PAYPAL_MODE='')

        self.assertEqual(result.stdout.strip(), 'off off', result.stderr)


class EnvironmentTest(SimpleTestCase):

    def test_admin_address(self):
        result = load_production(
            'settings.WAGTAILADMIN_BASE_URL', WAGTAILADMIN_BASE_URL='https://studio.test/')

        self.assertEqual(result.stdout.strip(), 'https://studio.test', result.stderr)

    def test_stuck_mail_server_does_not_block_a_request(self):
        """Più breve dei 60 secondi dopo i quali nginx risponde 504."""
        self.assertLessEqual(settings.EMAIL_TIMEOUT, 15)


@override_settings(
    DEBUG=False,
    EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
    EMAIL_HOST='smtp.studio.test',
    DEFAULT_FROM_EMAIL='Studio <info@studio.test>',
    STRIPE_MODE='off',
    PAYPAL_MODE='live',
    WAGTAILADMIN_BASE_URL='https://studio.test',
)
class ProductionChecksTest(SimpleTestCase):

    def ids(self):
        return [m.id for m in run_checks() if m.id in ('sld_project.E002', 'sld_project.E003', 'sld_project.W001')]

    def test_complete_configuration(self):
        self.assertEqual(self.ids(), [])

    def test_mail_that_would_not_arrive(self):
        for name, value in (
            ('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend'),
            ('EMAIL_BACKEND', 'django.core.mail.backends.dummy.EmailBackend'),
            ('EMAIL_HOST', ''),
            ('DEFAULT_FROM_EMAIL', ''),
            ('DEFAULT_FROM_EMAIL', 'Studio <info@example.com>'),
        ):
            with self.subTest(name, value=value), override_settings(**{name: value}):
                self.assertEqual(self.ids(), ['sld_project.E002'])

    def test_payment_mode_written_wrong(self):
        """Varrebbe "off" senza dirlo: nessuno potrebbe più pagare."""
        for name, value in (('PAYPAL_MODE', 'production'), ('STRIPE_MODE', 'on')):
            with self.subTest(name), override_settings(**{name: value}):
                self.assertEqual(self.ids(), ['sld_project.E003'])

    def test_payment_mode_as_it_can_be_written(self):
        for value in ('', 'off', ' Live ', 'sandbox'):
            with self.subTest(value), override_settings(PAYPAL_MODE=value):
                self.assertEqual(self.ids(), [])

    def test_admin_address_missing(self):
        with override_settings(WAGTAILADMIN_BASE_URL='http://localhost:8000'):
            self.assertEqual(self.ids(), ['sld_project.W001'])

    def test_development_is_not_checked(self):
        with override_settings(DEBUG=True, EMAIL_HOST='', WAGTAILADMIN_BASE_URL='http://localhost:8000'):
            self.assertEqual(self.ids(), [])
