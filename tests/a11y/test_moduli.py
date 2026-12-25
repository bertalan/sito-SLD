"""Quello che i moduli dicono ai lettori di schermo mentre si compilano."""
import pytest

from tests.a11y.test_axe import _apri

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_sezione_fattura_dice_se_e_aperta(sito, pagina):
    _apri(pagina, sito + '/prenota/')
    pulsante = pagina.get_by_role('button', name='Dati per la fattura')
    sezione = pagina.locator('#' + (pulsante.get_attribute('aria-controls') or 'manca'))

    for aperta in (False, True, False):
        assert pulsante.get_attribute('aria-expanded') == str(aperta).lower()
        assert sezione.locator('#invoice-name').is_visible() == aperta
        pulsante.focus()
        pagina.keyboard.press('Enter')
