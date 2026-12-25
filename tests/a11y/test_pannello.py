"""Il pannello Accessibilità da tastiera e con un lettore di schermo."""
import pytest
from playwright.sync_api import expect

from tests.a11y.test_axe import _apri, _chiudi_banner

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def aperto(sito, pagina):
    """Pannello aperto con Invio, a cookie già scelti."""
    _apri(pagina, sito + '/contatti/')
    pagina.evaluate('localStorage.clear()')
    pagina.reload()
    _chiudi_banner(pagina, 'contatti')
    pagina.apri = pagina.get_by_role('button', name='Opzioni di accessibilità')
    pagina.apri.press('Enter')
    pagina.pannello = pagina.get_by_role('dialog', name='Accessibilità')
    expect(pagina.pannello).to_be_visible()
    return pagina


def test_aprendolo_ci_si_entra(aperto):
    expect(aperto.pannello).to_be_focused()
    expect(aperto.locator('#a11y-toggle')).to_have_attribute('aria-expanded', 'true')
    aperto.keyboard.press('Tab')
    expect(aperto.get_by_role('button', name='Chiudi pannello accessibilità')).to_be_focused()

    aperto.keyboard.press('Escape')
    expect(aperto.pannello).to_be_hidden()
    expect(aperto.apri).to_be_focused()


@pytest.mark.parametrize('tasto', ['Tab', 'Shift+Tab'])
def test_uscendone_si_chiude(aperto, tasto):
    """Restando aperto coprirebbe la pagina a chi continua con Tab."""
    comandi = aperto.pannello.get_by_role('button').or_(aperto.pannello.get_by_role('switch'))
    (comandi.last if tasto == 'Tab' else comandi.first).focus()
    aperto.keyboard.press(tasto)

    expect(aperto.pannello).to_be_hidden()
    expect(aperto.apri).to_be_focused()


def test_ogni_comando_ha_il_nome_che_si_vede(aperto):
    """Chi detta "clicca Evidenzia Link" deve trovarlo (WCAG 2.5.3), e lo stato lo dice l'interruttore."""
    for nome in ('Evidenzia Link', 'Focus Potenziato', 'Blocca Animazioni', 'Modalità Lettura', 'Cursore Grande'):
        interruttore = aperto.pannello.get_by_role('switch', name=nome, exact=True)
        for acceso in ('false', 'true', 'false'):
            expect(interruttore).to_have_attribute('aria-checked', acceso)
            interruttore.press('Space')


def test_contrasto_dice_quale_e_attivo(aperto):
    contrasto = aperto.pannello.get_by_role('group', name='Contrasto')
    for nome in ('Alto', 'Invertito', 'Normale'):
        contrasto.get_by_role('button', name=nome, exact=True).press('Enter')
        expect(contrasto.get_by_role('button', pressed=True)).to_have_text(nome)


def test_dimensione_del_testo_annunciata(aperto):
    misura = aperto.pannello.get_by_role('group', name='Dimensione Testo')
    misura.get_by_role('button', name='A+ Aumenta dimensione testo').press('Enter')
    annuncio = misura.locator('[aria-live=polite]')
    expect(annuncio).to_have_text('110%')


def test_niente_annunci_mentre_la_pagina_si_apre(sito, pagina):
    """Il widget ricalcola la posizione più volte: sono solo stili, chi ascolta non deve accorgersene."""
    pagina.add_init_script("""
        window.cambi = [];
        document.addEventListener('DOMContentLoaded', () => new MutationObserver(m => cambi.push(...m)).observe(
            document.body, {subtree: true, childList: true, characterData: true}));""")
    _apri(pagina, sito + '/contatti/')
    pagina.wait_for_timeout(1500)
    assert pagina.evaluate("""cambi.filter(c => (c.target.closest ? c.target : c.target.parentElement)
        .closest('[aria-live], [role=status], [role=alert], .a11y-widget [role]')).length""") == 0
