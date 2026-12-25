"""
Impostazioni Studio nei test: con la sola email degli avvisi, oppure compilate.
"""
from tests.factories import SiteSettingsFactory

# Valori riconoscibili per i segnaposto di settings.py: non devono mai uscire dal sito
FAKE_STUDIO = {
    'STUDIO_NAME': 'FINTO', 'STUDIO_ADDRESS': 'FINTO', 'STUDIO_PHONE': 'FINTO', 'STUDIO_PEC': 'finto@example.com',
    'STUDIO_WEBSITE': 'finto.example.com', 'STUDIO_MAPS_URL': 'https://finto.example.com',
}
PLACEHOLDERS = ('FINTO', 'finto', 'Mario Rossi', 'Via Roma', '12345678', 'info@example', 'avvocato@pec', 'demo', 'None')


class StudioDataMixin:

    STUDIO = {
        'studio_name': 'Studio Legale Bianchi', 'lawyer_name': 'Avv. Anna Bianchi',
        'address': 'Piazza Mazzini 72', 'phone': '+39 0832 111111', 'email': 'info@bianchi.example.com',
        'email_pec': 'bianchi@pec.bianchi.example.com', 'website': 'www.bianchi.example.com',
        'maps_url': 'https://maps.bianchi.example.com/',
    }

    def setUp(self):
        super().setUp()
        SiteSettingsFactory(lawyer_name='')

    def fill_studio(self, **fields):
        SiteSettingsFactory(**{**self.STUDIO, **fields})

    def assert_nothing_missing_shows(self, text):
        """Niente segnaposto, etichette senza valore, titoli senza contenuto o buchi nel testo."""
        for placeholder in PLACEHOLDERS:
            self.assertNotIn(placeholder, text)
        self.assertNotRegex(text, r'(Email|PEC|Tel|Mobile|Web|Mappa|Indirizzo|raggiungerci):\s*(\n|\\n|<|$)')
        self.assertNotRegex(text, r':[ ]*(\n|\\n)[ ]*(\n|\\n|$)')
        self.assertNotIn('\\n\\n\\n', text)
        if '<html>' not in text:
            self.assertNotIn('\n\n\n', text)
