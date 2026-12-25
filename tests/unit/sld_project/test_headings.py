"""
I titoli delle pagine pubbliche scendono di un livello alla volta (h1, h2, h3):
chi usa un lettore di schermo naviga per titoli e un salto sembra un pezzo mancante.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

PAGES = [
    path for path in Path(settings.BASE_DIR).glob('*/templates/**/*.html')
    if 'admin' not in path.parts and path.name != 'welcome_page.html'
    and '<h1' in path.read_text()
]


class HeadingOrderTest(SimpleTestCase):

    def test_no_level_is_skipped(self):
        self.assertGreater(len(PAGES), 10)
        for path in PAGES:
            levels = [int(level) for level in re.findall(r'<h([1-6])\b', path.read_text())]
            jumps = [(a, b) for a, b in zip([0, *levels], levels) if b > a + 1]
            with self.subTest(path.name):
                self.assertEqual(jumps, [], f'livelli in ordine di pagina: {levels}')
