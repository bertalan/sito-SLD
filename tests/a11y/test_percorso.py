"""Una prenotazione intera senza mai toccare il mouse, con il pagamento online non disponibile."""
import re

import pytest
from playwright.sync_api import expect

from booking.models import Appointment
from tests.a11y.test_axe import _apri, _controlla, _ferma
from tests.factories import PDF_BYTES

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _vai(pagina, elemento):
    """Solo Tab, in avanti: se l'elemento non arriva la pagina non è usabile da tastiera."""
    for _ in range(60):
        pagina.keyboard.press('Tab')
        if elemento.count() and elemento.evaluate('e => e === document.activeElement'):
            return
    raise AssertionError(f'Con Tab non si arriva a {elemento}')


@pytest.mark.parametrize('larghezza', [1280, 390])
def test_prenotazione_da_sola_tastiera(sito, pagina, settings, larghezza):
    settings.STRIPE_MODE = settings.PAYPAL_MODE = 'off'
    pagina.set_viewport_size({'width': larghezza, 'height': 780})
    _apri(pagina, sito + '/prenota/')
    tasti, stato = pagina.keyboard, pagina.locator('#booking-status')

    pagina.keyboard.press('Tab')
    expect(pagina.get_by_role('link', name='Vai al contenuto principale')).to_be_focused()
    tasti.press('Enter')
    expect(pagina.locator('main')).to_be_focused()

    _vai(pagina, pagina.locator('.date-btn').nth(1))
    giorno = pagina.locator('.date-btn').nth(1).get_attribute('data-date')
    tasti.press('Enter')
    expect(pagina.get_by_role('heading', name='Orari disponibili')).to_be_focused()
    _vai(pagina, pagina.locator('.time-btn').nth(2))
    ora = pagina.locator('.time-btn').nth(2).inner_text()
    tasti.press('Enter')
    _vai(pagina, pagina.locator('.duration-btn[data-slots="2"]'))
    tasti.press('Space')
    expect(stato).to_have_text(re.compile(f'^Scelto .* dalle {ora} alle .*, 60 minuti'))

    for etichetta, testo in (('Nome *', 'Anna'), ('Cognome *', 'Verdi'), ('Email *', 'anna@example.com'),
                             ('Telefono *', '+39 333 1234567')):
        _vai(pagina, pagina.get_by_label(etichetta, exact=True))
        tasti.type(testo)
    _vai(pagina, pagina.get_by_role('radio', name='Videochiamata'))
    tasti.press('ArrowLeft')
    expect(pagina.get_by_role('radio', name='In presenza')).to_be_checked()
    _vai(pagina, pagina.get_by_label('Note *'))
    tasti.type('Sfratto')
    _vai(pagina, pagina.locator('#file-input'))
    with pagina.expect_file_chooser() as scelta:
        tasti.press('Enter')
    scelta.value.set_files({'name': 'atto.pdf', 'mimeType': 'application/pdf', 'buffer': PDF_BYTES})
    expect(pagina.locator('#file-status')).to_have_text('Aggiunto atto.pdf. 1 allegato.')
    _vai(pagina, pagina.locator('#privacy-consent'))
    tasti.press('Space')
    _vai(pagina, pagina.get_by_role('button', name='Richiedi appuntamento'))
    tasti.press('Enter')

    pagina.wait_for_url('**/prenota/richiesta-ricevuta/')
    expect(pagina).to_have_title(re.compile('^\\s*Richiesta ricevuta'))
    expect(pagina.get_by_role('heading', level=1)).to_have_text(re.compile(r'RICHIESTA\s*RICEVUTA', re.I))
    _ferma(pagina)
    assert _controlla(pagina)[0] == set()

    richiesta = Appointment.objects.get()
    assert (richiesta.status, richiesta.date.isoformat(), richiesta.time.strftime('%H:%M'), richiesta.slot_count,
            richiesta.first_name, richiesta.notes, richiesta.consultation_type) == (
        'lead', giorno, ora, 2, 'Anna', 'Sfratto', 'in_person')
    assert richiesta.attachments.get().original_filename == 'atto.pdf'
