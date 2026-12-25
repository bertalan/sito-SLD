"""Allegati di prenotazioni e domiciliazioni: da tastiera e con un lettore di schermo."""
import re

import pytest
from playwright.sync_api import expect

from tests.a11y.test_axe import _apri
from tests.a11y.test_modalita import COLPITO

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Pagina -> campo che precede gli allegati, campo degli allegati, suo nome
MODULI = {
    '/prenota/': ('#notes', '#file-input', 'Allegati (opzionale)'),
    '/domiciliazioni/': ('#note-input', '#documents-input', 'Documenti Allegati'),
}
TROPPO_GRANDE = {'/prenota/': 21, '/domiciliazioni/': 11}


def _file(nome, mega=0):
    return {'name': nome, 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4' + b'0' * (mega * 1024 * 1024)}


def _scelti(campo):
    """I file che il modulo spedirebbe."""
    return campo.evaluate('campo => [...campo.files].map(file => file.name)')


@pytest.fixture(params=MODULI)
def modulo(request, sito, pagina):
    _apri(pagina, sito + request.param)
    prima, selettore, nome = MODULI[request.param]
    pagina.percorso, pagina.prima, pagina.nome = request.param, prima, nome
    pagina.campo = pagina.locator(selettore)
    pagina.stato, pagina.errore = pagina.locator('#file-status'), pagina.locator(f'{selettore}-error')
    return pagina


def test_scelta_da_tastiera(modulo):
    modulo.locator(modulo.prima).focus()
    modulo.keyboard.press('Tab')

    expect(modulo.campo).to_be_focused()
    expect(modulo.campo).to_have_accessible_name(modulo.nome)
    expect(modulo.campo).to_have_accessible_description(re.compile('PDF.*max'))
    # Il campo vero non si vede: il focus si mostra sul riquadro, che deve essere sullo schermo
    assert modulo.locator('.border-dashed').evaluate('e => getComputedStyle(e).outlineStyle') == 'solid'
    assert modulo.evaluate(COLPITO, '.border-dashed') == 'ok'
    with modulo.expect_file_chooser() as scelta:
        modulo.keyboard.press('Enter')
    scelta.value.set_files([_file('procura.pdf'), _file('atto.pdf')])

    assert _scelti(modulo.campo) == ['procura.pdf', 'atto.pdf']
    expect(modulo.stato).to_have_text('Aggiunti procura.pdf, atto.pdf. 2 allegati.')


def test_riquadro_ancora_cliccabile(modulo):
    with modulo.expect_file_chooser() as scelta:
        modulo.locator('.border-dashed').click()
    scelta.value.set_files(_file('procura.pdf'))

    assert _scelti(modulo.campo) == ['procura.pdf']


def test_file_trascinati(modulo):
    """Il riquadro invita a trascinarli: senza ascoltarlo il browser aprirebbe il file al posto del modulo."""
    modulo.evaluate("""() => {
        const dati = new DataTransfer();
        dati.items.add(new File(['x'], 'procura.pdf'));
        dati.items.add(new File(['x'], 'virus.exe'));
        document.querySelector('.border-dashed').dispatchEvent(
            new DragEvent('drop', {dataTransfer: dati, bubbles: true, cancelable: true}));
    }""")

    assert _scelti(modulo.campo) == ['procura.pdf']
    expect(modulo.errore).to_contain_text('virus.exe')


def test_rimozione_da_tastiera(modulo):
    modulo.campo.set_input_files([_file('a.pdf'), _file('b.pdf')])
    modulo.campo.set_input_files(_file('c.pdf'))
    assert _scelti(modulo.campo) == ['a.pdf', 'b.pdf', 'c.pdf']
    expect(modulo.get_by_role('list', name='File allegati').get_by_role('listitem')).to_have_count(3)

    # Il focus passa al file successivo, poi al precedente, e alla fine torna al campo
    modulo.get_by_role('button', name='Rimuovi b.pdf').focus()
    modulo.keyboard.press('Enter')
    expect(modulo.stato).to_have_text('Rimosso b.pdf. 2 allegati.')
    expect(modulo.get_by_role('button', name='Rimuovi c.pdf')).to_be_focused()
    modulo.keyboard.press('Enter')
    expect(modulo.stato).to_have_text('Rimosso c.pdf. 1 allegato.')
    expect(modulo.get_by_role('button', name='Rimuovi a.pdf')).to_be_focused()
    modulo.keyboard.press('Enter')
    expect(modulo.stato).to_have_text('Rimosso a.pdf. Nessun allegato.')
    expect(modulo.campo).to_be_focused()
    assert _scelti(modulo.campo) == []


def test_file_troppo_grande(modulo):
    """Si dice subito quale e perché; gli altri restano."""
    modulo.campo.set_input_files([_file('procura.pdf'), _file('scansione.pdf', TROPPO_GRANDE[modulo.percorso])])

    assert _scelti(modulo.campo) == ['procura.pdf']
    expect(modulo.errore).to_contain_text('MB')
    expect(modulo.stato).to_have_text(re.compile(r'^scansione\.pdf non è stato aggiunto: .*MB.*Aggiunto procura\.pdf\. 1 allegato\.$'))
    expect(modulo.campo).to_have_accessible_description(re.compile('scansione.pdf'))

    modulo.campo.set_input_files(_file('atto.pdf'))
    expect(modulo.errore).to_be_empty()


def test_nome_del_file_mai_letto_come_html(modulo):
    modulo.campo.set_input_files(_file('<img src=x onerror=window.colpito=1>.pdf'))

    expect(modulo.get_by_role('listitem').filter(has_text='<img src=x')).to_have_count(1)
    assert modulo.evaluate('window.colpito') is None
