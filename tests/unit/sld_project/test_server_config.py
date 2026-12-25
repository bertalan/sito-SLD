"""File letti all'avvio del server: .env e gunicorn.conf.py."""
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from dotenv import dotenv_values
from gunicorn.config import Config

ENV = r'''
SEMPLICE=valore
VIRGOLETTE="Studio Legale D'Onofrio"
CANCELLETTO_VIRGOLETTE="ab#cd # ef"
CANCELLETTO_APICI='ab#cd # ef'
CANCELLETTO_NUDO=ab#cd
COMMENTO_IN_CODA=valore # commento
SPAZI_NUDI=due parole
SPAZI_ATTORNO = valore
SIMBOLI='a%b!c@d=e\f"g'
EMAIL="Studio <studio@example.com>"
VUOTO=
'''

VALORI = {
    'SEMPLICE': 'valore',
    'VIRGOLETTE': "Studio Legale D'Onofrio",
    'CANCELLETTO_VIRGOLETTE': 'ab#cd # ef',
    'CANCELLETTO_APICI': 'ab#cd # ef',
    'CANCELLETTO_NUDO': 'ab#cd',
    'COMMENTO_IN_CODA': 'valore',
    'SPAZI_NUDI': 'due parole',
    'SPAZI_ATTORNO': 'valore',
    'SIMBOLI': 'a%b!c@d=e\\f"g',
    'EMAIL': 'Studio <studio@example.com>',
    'VUOTO': '',
}


class ServerConfigTest(SimpleTestCase):

    def test_env_file_keeps_quotes_spaces_and_hashes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '.env'
            path.write_text(ENV)
            self.assertEqual(dotenv_values(path), VALORI)

    def test_gunicorn_opens_no_control_socket(self):
        values = {}
        exec(Path(settings.BASE_DIR, 'gunicorn.conf.py').read_text(), values)
        config = Config()
        for name, value in values.items():
            if name in config.settings:
                config.set(name, value)
        self.assertTrue(config.control_socket_disable)
        self.assertEqual(config.timeout, 120)
