"""
Verifica che PayPal accetti le credenziali del sito. Non crea ordini e non muove denaro.

Uso:
    python manage.py test_paypal
"""
import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from booking.payment_config import payment_config
from booking.payment_service import PayPalError, RealPayPalProvider


class Command(BaseCommand):
    help = 'Verifica che PayPal accetti le credenziali del sito, nella modalità configurata'

    def handle(self, *args, **options):
        if payment_config.is_demo_mode:
            raise CommandError('Non verificato: il sito è in modalità demo (PAYMENT_MODE), PayPal non si contatta.')
        if not payment_config.paypal_enabled:
            raise CommandError('Non verificato: PayPal è spento (PAYPAL_MODE).')
        for name in ('PAYPAL_CLIENT_ID', 'PAYPAL_CLIENT_SECRET'):
            if not getattr(settings, name, ''):
                raise CommandError(f'Non verificato: nella configurazione manca {name}.')

        mode = payment_config.paypal_mode
        # Mai il testo degli errori imprevisti: può contenere le credenziali
        try:
            RealPayPalProvider()._get_access_token()
        except PayPalError as e:
            raise CommandError(f'{e} (modalità {mode}).') from None
        except requests.RequestException as e:
            raise CommandError(f'PayPal non risponde ({type(e).__name__}): riprova, poi controlla la rete.') from None
        except Exception as e:
            raise CommandError(f'Verifica non riuscita: {type(e).__name__}.') from None

        self.stdout.write(self.style.SUCCESS(f'PayPal: credenziali accettate (modalità {mode}).'))
