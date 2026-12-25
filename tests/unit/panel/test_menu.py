"""
Le voci aggiunte al menu del pannello portano alle pagine giuste.
"""
from unittest.mock import patch

from django.test import TestCase

from tests.panel import PanelMixin


@patch('booking.google_calendar.sync_google_calendar_events', return_value=True)
class MenuTest(PanelMixin, TestCase):

    def assert_opens(self, entries, expected):
        """expected: etichetta → testi da leggere nella pagina."""
        self.assertEqual(list(entries), list(expected))
        for label, texts in expected.items():
            with self.subTest(label):
                page = self.open(entries[label])
                for text in texts:
                    self.assertIn(text, page.text)

    def test_bookings(self, _sync):
        self.assert_opens(self.menu()['Prenotazioni'], {
            '📅 Calendario': ['Calendario Studio', 'Prossimi appuntamenti', 'Settimana'],
            'Appuntamenti': ['Appuntamenti', 'Aggiungi Appuntamento'],
            '🔄 Verifica allineamento': ['Verifica Allineamento', 'Appuntamenti locali'],
            'Regole disponibilità': ['Regole di disponibilità', 'Aggiungi Regola di disponibilità'],
            'Date bloccate': ['Date bloccate', 'Aggiungi Data bloccata'],
        })

    def test_domiciliazioni(self, _sync):
        self.assert_opens(self.menu()['Domiciliazioni'], {
            'Richieste': ['Richieste domiciliazione', 'Aggiungi Richiesta domiciliazione'],
        })

    def test_studio_settings(self, _sync):
        page = self.open(self.menu()['Impostazioni']['Impostazioni Studio'])

        self.assertIn('Identità Studio', page.text)

    def test_other_tables(self, _sync):
        """Le tabelle senza una voce propria si aprono dall'elenco degli snippet."""
        index = self.open(self.menu()['Snippets'])

        for label in ('Aree di attività', 'Categorie articoli', 'Link Social'):
            with self.subTest(label):
                self.assertIn('Aggiungi', self.open(index.link(label)).text)
