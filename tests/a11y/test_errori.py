"""Gli errori dei moduli: accanto al campo, letti insieme al suo nome, senza perdere ciò che si è scritto."""
import re

import pytest
from playwright.sync_api import expect

from sld_project.models import SiteSettings
from tests.a11y.test_axe import _apri, _controlla
from tests.factories import PDF_BYTES

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

DATI = {'first_name': 'Anna', 'last_name': 'Verdi', 'email': 'anna@example.com',
        'phone': '+39 333 1234567', 'notes': 'Sfratto'}
RICHIESTA = {'nome_avvocato': 'Avv. Luca Neri', 'email': 'luca@example.com', 'numero_rg': '77/2098',
             'data_udienza': '2098-01-06', 'attivita_richieste': 'Mera comparizione'}


def _errato(campo, testo):
    """Il campo si dichiara errato e la spiegazione, visibile, si legge con lui."""
    expect(campo).to_have_attribute('aria-invalid', 'true')
    expect(campo).to_have_accessible_description(re.compile(testo))
    expect(campo.page.get_by_text(re.compile(testo)).first).to_be_visible()


def _corretto(campo):
    expect(campo).not_to_have_attribute('aria-invalid', 'true')
    expect(campo).not_to_have_accessible_description(re.compile('obbligatorio|completo'))


@pytest.fixture
def modulo(sito, pagina):
    """Le finestre del browser coprono la pagina e non si collegano a nessun campo: nemmeno una."""
    finestre = []
    pagina.on('dialog', lambda finestra: (finestre.append(finestra.message), finestra.dismiss()))
    pagina.sito = sito
    yield pagina
    assert finestre == []


@pytest.fixture
def prenota(modulo):
    _apri(modulo, modulo.sito + '/prenota/')
    modulo.wait_for_selector('.date-btn')
    modulo.invio = modulo.locator('#submit-btn')
    modulo.stato = modulo.locator('#booking-status')
    modulo.inviate = []
    return modulo


def _compila(pagina, dati):
    for nome, valore in dati.items():
        pagina.fill(f'main [name={nome}]', valore)
    pagina.check('main [name=privacy_consent]')


def _pronta(pagina):
    """Tutto compilato, un allegato compreso."""
    pagina.locator('.date-btn').first.click()
    pagina.locator('.time-btn').first.click()
    _compila(pagina, DATI)
    pagina.set_input_files('#file-input', {
        'name': 'atto.pdf', 'mimeType': 'application/pdf', 'buffer': PDF_BYTES})


def _rispondi(pagina, **risposta):
    pagina.unroute('**/prenota/checkout/')
    pagina.route('**/prenota/checkout/', lambda route: (
        pagina.inviate.append(route.request), route.fulfill(**risposta)))


def _tutto_al_suo_posto(pagina):
    for nome, valore in DATI.items():
        expect(pagina.locator(f'main [name={nome}]')).to_have_value(valore)
    expect(pagina.locator('main [name=privacy_consent]')).to_be_checked()
    expect(pagina.locator('.time-btn[aria-pressed=true]')).to_have_count(1)
    assert pagina.locator('#file-input').evaluate('campo => campo.files[0].name') == 'atto.pdf'


def test_prenotazione_vuota(prenota):
    _rispondi(prenota, json={})
    prenota.invio.press('Enter')

    # Prima il giorno, che viene prima del modulo
    giorno = prenota.locator('.date-btn').first
    expect(giorno).to_be_focused()
    expect(giorno).to_have_accessible_description('Scegli un giorno e un orario.')
    for nome in DATI:
        _errato(prenota.locator(f'main [name={nome}]'), 'Questo campo è obbligatorio')
    _errato(prenota.locator('main [name=privacy_consent]'), 'consenso')
    expect(prenota.stato).to_have_text('Richiesta non inviata: 7 punti da correggere.')
    assert _controlla(prenota)[0] == set()

    giorno.press('Enter')
    prenota.locator('.time-btn').first.press('Enter')
    expect(prenota.locator('#slot-error')).to_be_empty()
    prenota.invio.press('Enter')
    expect(prenota.get_by_label('Nome *', exact=True)).to_be_focused()
    prenota.keyboard.type('Anna')
    _corretto(prenota.get_by_label('Nome *', exact=True))
    assert prenota.inviate == []


def test_manca_solo_l_orario(prenota):
    _rispondi(prenota, json={})
    _compila(prenota, DATI)
    prenota.locator('.date-btn').first.click()
    prenota.locator('.time-btn').first.wait_for()
    prenota.invio.press('Enter')

    expect(prenota.locator('.time-btn').first).to_be_focused()
    expect(prenota.locator('.time-btn').first).to_have_accessible_description('Scegli un orario.')
    assert prenota.inviate == []


def test_email_scritta_a_meta(prenota):
    _pronta(prenota)
    prenota.fill('main [name=email]', 'anna@')
    prenota.invio.press('Enter')

    expect(prenota.locator('main [name=email]')).to_be_focused()
    _errato(prenota.locator('main [name=email]'), 'indirizzo email completo')
    expect(prenota.stato).to_have_text('Richiesta non inviata: 1 punto da correggere.')


def test_pec_sbagliata_nella_sezione_chiusa(prenota):
    _pronta(prenota)
    prenota.evaluate("document.getElementById('invoice-pec').value = 'fatture'")
    prenota.invio.press('Enter')

    expect(prenota.locator('#invoice-pec')).to_be_focused()
    _errato(prenota.locator('#invoice-pec'), 'indirizzo email completo')


def test_campo_rifiutato_dal_server(prenota):
    _pronta(prenota)
    _rispondi(prenota, status=400, json={'error': 'Codice SDI: Servono 7 lettere', 'field': 'invoice_sdi'})
    prenota.invio.press('Enter')

    campo = prenota.locator('#invoice-sdi')
    expect(campo).to_be_focused()
    _errato(campo, 'Servono 7 lettere')
    _tutto_al_suo_posto(prenota)

    # Corretto il campo si invia di nuovo, senza ricaricare
    prenota.keyboard.type('ABC1234')
    _corretto(campo)
    _rispondi(prenota, json={'url': '/contatti/'})
    prenota.invio.press('Enter')
    prenota.wait_for_url('**/contatti/')
    assert len(prenota.inviate) == 2


def test_orario_appena_occupato(prenota):
    _pronta(prenota)
    _rispondi(prenota, status=400, json={'error': "L'orario scelto è stato appena occupato.", 'field': 'time'})
    prenota.invio.press('Enter')

    scelto = prenota.locator('.time-btn[aria-pressed=true]')
    expect(scelto).to_be_focused()
    expect(scelto).to_have_accessible_description(re.compile('appena occupato'))
    _tutto_al_suo_posto(prenota)


def test_allegato_rifiutato_dal_server(prenota):
    _pronta(prenota)
    _rispondi(prenota, status=400, json={'error': 'File "atto.pdf": contenuto diverso', 'field': 'attachments'})
    prenota.invio.press('Enter')

    expect(prenota.locator('#file-input')).to_be_focused()
    _errato(prenota.locator('#file-input'), 'contenuto diverso')


@pytest.mark.parametrize('guasto, testo', [
    (lambda route: route.fulfill(status=429, json={'error': 'Troppe richieste.'}), 'Troppe richieste'),
    (lambda route: route.abort(), 'controlla la connessione'),
    (lambda route: route.fulfill(status=502, body='<h1>Bad gateway</h1>'), 'controlla la connessione'),
])
def test_errore_che_non_riguarda_un_campo(prenota, guasto, testo):
    """L'avviso compare sopra il pulsante, che tiene il focus: si può riprovare subito."""
    _pronta(prenota)
    prenota.route('**/prenota/checkout/', guasto)
    prenota.invio.press('Enter')

    expect(prenota.get_by_role('alert').filter(has_text=re.compile(testo))).to_be_visible()
    expect(prenota.invio).to_be_focused()
    expect(prenota.invio).to_contain_text(re.compile('Procedi al pagamento|Richiedi appuntamento'))
    _tutto_al_suo_posto(prenota)

    _rispondi(prenota, json={'url': '/contatti/'})
    prenota.keyboard.press('Enter')
    prenota.wait_for_url('**/contatti/')


def test_due_invii_insieme_ne_mandano_uno(prenota):
    _pronta(prenota)
    in_attesa = []
    prenota.route('**/prenota/checkout/', in_attesa.append)
    prenota.invio.press('Enter')
    prenota.invio.press('Enter')
    expect(prenota.stato).to_have_text('Elaborazione in corso...')
    prenota.wait_for_timeout(200)
    assert len(in_attesa) == 1


@pytest.fixture
def domiciliazioni(modulo):
    SiteSettings.objects.update(domiciliazioni_tribunali='lecce|Tribunali di Lecce\nunep|UNEP di Lecce')
    _apri(modulo, modulo.sito + '/domiciliazioni/')
    modulo.invio = modulo.get_by_role('button', name='Invia richiesta domiciliazione')
    return modulo


def test_domiciliazione_vuota(domiciliazioni):
    domiciliazioni.select_option('#tribunale-select', 'lecce')
    domiciliazioni.invio.press('Enter')

    expect(domiciliazioni.locator('#nome-avvocato-input')).to_be_focused()
    for nome in RICHIESTA:
        _errato(domiciliazioni.locator(f'main [name={nome}]'), 'Questo campo è obbligatorio')
    _errato(domiciliazioni.locator('#servizio-select'), 'Scegli una voce')
    _errato(domiciliazioni.locator('main [name=privacy_consent]'), 'consenso')
    expect(domiciliazioni.locator('#form-status')).to_have_text('Richiesta non inviata: 7 punti da correggere.')
    assert _controlla(domiciliazioni)[0] == set()

    # Per l'UNEP numero e data non servono: l'errore sparisce con l'obbligo
    domiciliazioni.select_option('#tribunale-select', 'unep')
    _corretto(domiciliazioni.locator('#numero-rg-input'))


def test_domiciliazione_rifiutata_dal_server(domiciliazioni):
    domiciliazioni.select_option('#tribunale-select', 'lecce')
    domiciliazioni.select_option('#servizio-select', index=1)
    _compila(domiciliazioni, {**RICHIESTA, 'sezione': 'X' * 60})
    domiciliazioni.set_input_files('#documents-input', {
        'name': 'finto.pdf', 'mimeType': 'application/pdf', 'buffer': b'testo'})
    # Per i controlli contro i bot il modulo è aperto da un minuto
    domiciliazioni.evaluate("document.getElementById('form-ts').value -= 60")
    domiciliazioni.invio.press('Enter')

    # Il riepilogo dice anche di allegare di nuovo i documenti: il focus parte da lì
    riepilogo = domiciliazioni.locator('#richiesta-non-inviata')
    expect(riepilogo).to_be_focused()
    _errato(domiciliazioni.locator('#sezione-input'), 'Sezione: ')
    _errato(domiciliazioni.locator('#documents-input'), 'finto.pdf')
    for nome, valore in RICHIESTA.items():
        expect(domiciliazioni.locator(f'main [name={nome}]')).to_have_value(valore)

    riepilogo.get_by_role('link', name=re.compile('^Sezione')).press('Enter')
    expect(domiciliazioni.locator('#sezione-input')).to_be_focused()
