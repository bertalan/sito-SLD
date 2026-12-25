"""Il calendario di /prenota/ da tastiera e con un lettore di schermo."""
import re
from datetime import date

import pytest
from playwright.sync_api import expect

from domiciliazioni.views import format_date_italian
from tests.a11y.test_axe import _apri

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _nome(giorno):
    """'2026-12-28' -> 'lunedì 28 dicembre 2026'"""
    return format_date_italian(date.fromisoformat(giorno)).lower()


@pytest.fixture
def calendario(sito, pagina):
    _apri(pagina, sito + '/prenota/')
    pagina.stato = pagina.locator('#booking-status')
    pagina.mese = pagina.locator('#calendar-month')
    # Gli ultimi giorni del mese il calendario si apre da solo sul mese dopo
    pagina.wait_for_selector('.date-btn')
    return pagina


def _scegli_giorno(pagina, indice=0):
    """Da tastiera: Invio sul giorno, come dopo esserci arrivati con Tab."""
    giorno = pagina.locator('.date-btn').nth(indice)
    pagina.keyboard.press('Tab')
    giorno.focus()
    pagina.keyboard.press('Enter')
    return giorno


def test_ogni_giorno_dice_la_data_intera(calendario):
    liberi = calendario.locator('.date-btn')
    for giorno in liberi.all():
        expect(giorno).to_have_accessible_name(_nome(giorno.get_attribute('data-date')))
        expect(giorno).to_have_attribute('aria-pressed', 'false')

    chiusi = calendario.locator('#calendar').get_by_role('button', disabled=True)
    assert liberi.count() + chiusi.count() in range(28, 32)
    for giorno in chiusi.all():
        nome = giorno.get_attribute('aria-label')
        assert re.fullmatch(rf'\w+ {giorno.inner_text()} \w+ \d{{4}}, non disponibile', nome), nome


def test_cambio_di_mese(calendario):
    """Il pulsante premuto viene ridisegnato: il focus non deve perdersi."""
    precedente = calendario.get_by_role('button', name='Mese precedente')
    successivo = calendario.get_by_role('button', name='Mese successivo')
    # Sempre fino all'ultimo mese, poi indietro fino al primo
    visti = [calendario.mese.inner_text()]
    while successivo.is_visible():
        successivo.press('Enter')
        visti.append(calendario.mese.inner_text())
        expect(calendario.stato).to_have_text(re.compile(rf'^{visti[-1]}: .*giorn[oi] disponibil[ei]\.$', re.I))
        expect(successivo if successivo.is_visible() else precedente).to_be_focused()
    assert len(set(visti)) == len(visti) > 1

    while precedente.is_visible():
        precedente.press('Enter')
        expect(precedente if precedente.is_visible() else successivo).to_be_focused()


def test_dal_giorno_all_orario(calendario):
    giorno = _scegli_giorno(calendario)
    nome = _nome(giorno.get_attribute('data-date'))
    orari = calendario.get_by_role('group', name='Orari disponibili').get_by_role('button')

    expect(calendario.stato).to_have_text(re.compile(rf'^\d+ orari disponibili per {nome}\.$'))
    expect(giorno).to_have_attribute('aria-pressed', 'true')
    # Il focus passa agli orari, senza dover scorrere il resto del mese
    expect(calendario.get_by_role('heading', name='Orari disponibili')).to_be_focused()
    calendario.keyboard.press('Tab')
    expect(orari.first).to_be_focused()
    assert calendario.locator('#slots [aria-pressed=true]').count() == 0

    ora = orari.first.inner_text()
    calendario.keyboard.press('Enter')
    expect(calendario.get_by_role('button', name=ora, pressed=True)).to_be_focused()
    assert calendario.locator('#slots [aria-pressed=true]').count() == 1
    expect(calendario.stato).to_have_text(re.compile(rf'^Scelto {nome}, dalle {ora} alle [\d:]+, 30 minuti, €[\d,]+\.$'))
    expect(calendario.locator('.duration-btn[aria-pressed=true]')).to_have_attribute('data-slots', '1')


def test_durata_scelta(calendario):
    _scegli_giorno(calendario)
    calendario.locator('.time-btn').first.press('Enter')
    calendario.locator('.duration-btn[data-slots="2"]').press('Enter')

    expect(calendario.locator('.duration-btn[aria-pressed=true]')).to_have_attribute('data-slots', '2')
    expect(calendario.stato).to_contain_text('60 minuti')


def test_il_prezzo_segue_la_scelta(settings, sito, pagina):
    """Nuovo orario o nuovo giorno riportano la durata a 30 minuti: il pulsante deve dire quel prezzo."""
    settings.PAYPAL_MODE = 'sandbox'  # Solo per vedere il prezzo: non si invia nulla
    _apri(pagina, sito + '/prenota/')
    calendario, invio = pagina, pagina.locator('#btn-text')
    prezzo = re.compile(r'Procedi al pagamento - €' + '60,00')
    expect(invio).to_have_text(prezzo)

    def durata_doppia():
        calendario.locator('.time-btn').first.click()
        calendario.locator('.duration-btn[data-slots="2"]').click()
        expect(invio).not_to_have_text(prezzo)

    calendario.locator('.date-btn').first.click()
    durata_doppia()
    calendario.locator('.time-btn').nth(1).click()
    expect(invio).to_have_text(prezzo)

    durata_doppia()
    calendario.locator('.date-btn').nth(1).click()
    expect(invio).to_have_text(prezzo)


def test_col_mouse_il_focus_resta_dove_si_e_cliccato(calendario):
    calendario.locator('.date-btn').first.click()
    calendario.locator('.time-btn').first.wait_for()
    expect(calendario.locator('.date-btn').first).to_be_focused()


def test_nessun_orario(calendario):
    calendario.route('**/prenota/slots/**', lambda route: route.fulfill(json={'slots': []}))
    _scegli_giorno(calendario)
    expect(calendario.stato).to_contain_text('Nessun orario disponibile per ')


def test_scelta_ricordata_cambiando_mese(calendario):
    data = _scegli_giorno(calendario).get_attribute('data-date')
    calendario.get_by_role('button', name=re.compile('^Mese ')).last.press('Enter')
    calendario.get_by_role('button', name=re.compile('^Mese ')).first.press('Enter')

    expect(calendario.get_by_role('button', name=_nome(data), pressed=True)).to_have_class(re.compile('bg-brand-accent'))


def test_orari_non_arrivati(calendario):
    calendario.route('**/prenota/slots/**', lambda route: route.abort())
    _scegli_giorno(calendario)

    expect(calendario.locator('#slots')).to_contain_text('Non riusciamo a caricare gli orari')
    expect(calendario.stato).to_contain_text('Non riusciamo a caricare gli orari')


def test_conta_solo_l_ultimo_giorno_scelto(calendario):
    """Gli orari di un giorno lasciato, arrivati tardi, non coprono quelli del giorno nuovo."""
    in_attesa = []
    primo = calendario.locator('.date-btn').nth(0)
    calendario.route(f'**/prenota/slots/{primo.get_attribute("data-date")}/', in_attesa.append)
    primo.click()
    secondo = calendario.locator('.date-btn').nth(1)
    secondo.click()
    calendario.locator('.time-btn').first.wait_for()

    in_attesa[0].fulfill(json={'slots': []})
    calendario.wait_for_timeout(200)
    expect(calendario.locator('.time-btn').first).to_be_visible()
    expect(calendario.stato).to_contain_text(_nome(secondo.get_attribute('data-date')))
