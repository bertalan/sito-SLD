"""
Violazioni WCAG 2.2 A e AA trovate da axe sulle pagine tipo.

Si lancia a parte, perché apre un browser e carica Tailwind dalla rete:
    python -m pytest tests/a11y -n 2

axe trova solo una parte dei problemi: zero violazioni non vuol dire conforme.
Non misura il contrasto dei testi su sfumature o sotto altri elementi (titolo
della home, menu su schermo largo) né di quelli di un solo carattere (i giorni
da 1 a 9 del calendario).
"""
import re
from collections import Counter
from pathlib import Path

import pytest
from django.test import RequestFactory

from sld_project.colors import MIN_CONTRAST, contrast

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

AXE = Path(__file__).with_name('axe-4.14.1.min.js')
REGOLE = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
# Le altre regole che Wagtail segnala in rosso a chi guarda il sito da collegato
REGOLE_WAGTAIL = ['empty-heading', 'empty-table-header', 'heading-order', 'p-as-heading']
LARGHEZZE = (1280, 390)

PAGINE = {
    'home': '/',
    'home, pannelli aperti': '/',
    'prenota': '/prenota/',
    'prenota, orario scelto': '/prenota/',
    'richiesta ricevuta': '/prenota/richiesta-ricevuta/',
    'contatti': '/contatti/',
    'domiciliazioni': '/domiciliazioni/',
    'aree': '/aree-attivita/',
    'area': '/aree-attivita/famiglia/',
    'articoli': '/articoli/',
    'articolo': '/articoli/guida/',
    'ricerca': '/search/?query=divorzio',
    'ricerca, nessun risultato': '/search/?query=zzz',
    'privacy': '/privacy/',
    '404': '/pagina-inesistente/',
    '403': '/errore-403/',
    '500': '/errore-500/',
}

# Violazioni ancora presenti: elementi distinti per pagina e regola.
# Possono solo diminuire: se il numero cala il test chiede di abbassarlo qui.
AMMESSE = {
    # Il grande numero chiaro è decorativo e nascosto ai lettori di schermo:
    # il titolo sotto dice già tutto e WCAG 1.4.3 esclude le decorazioni
    '404': {'color-contrast': 1},
    '403': {'color-contrast': 1},
    '500': {'color-contrast': 1},
}


def _simula_errore(pagina, sito, nome):
    """403 e 500 non hanno un indirizzo: si serve l'HTML delle loro viste."""
    from sld_project import views

    vista = {'403': views.custom_403_view, '500': views.custom_500_view}[nome]
    html = vista(RequestFactory().get('/')).content.decode()
    pagina.route(sito + PAGINE[nome], lambda route: route.fulfill(
        body=html, content_type='text/html; charset=utf-8'))


def _apri(pagina, indirizzo):
    pagina.goto(indirizzo, wait_until='load')
    if not pagina.evaluate('!!window.tailwind'):
        pytest.skip('Tailwind (cdn.tailwindcss.com) non raggiungibile: '
                    'senza stile il contrasto non è misurabile')
    # min-h-screen sul body: la prova che Tailwind ha applicato le classi
    pagina.wait_for_function(
        'parseFloat(getComputedStyle(document.body).minHeight) === innerHeight')


def _ferma(pagina):
    """Attende la fine delle transizioni: i colori a metà strada ingannano axe."""
    pagina.wait_for_function(
        "document.getAnimations().every(a => a.playState !== 'running')")


def _mostra_banner(pagina, nome):
    if pagina.locator('#cookie-banner').count():
        pagina.wait_for_function(
            "!document.getElementById('cookie-banner').classList.contains('translate-y-full')")
    _ferma(pagina)


def _chiudi_banner(pagina, nome):
    if pagina.locator('#cookie-reject-btn').count():
        pagina.evaluate("document.getElementById('cookie-reject-btn').click()")
    _ferma(pagina)


def _prepara(pagina, nome):
    """Apre ciò che all'arrivo è nascosto."""
    if nome == 'prenota, orario scelto':
        pagina.evaluate("document.querySelector('.date-btn').click()")
        pagina.locator('.time-btn').first.wait_for()
        pagina.evaluate("document.querySelector('.time-btn').click()")
        pagina.evaluate('toggleInvoiceSection()')
        pagina.locator('.invoice-field').first.wait_for()
    elif nome == 'home, pannelli aperti':
        pagina.evaluate("document.getElementById('cookie-settings-btn').click()")
        pagina.evaluate(
            "document.getElementById('cookie-banner').classList.remove('translate-y-full')")
        pagina.evaluate("document.getElementById('a11y-toggle').click()")
        pagina.locator('#a11y-panel').wait_for()
    _ferma(pagina)


def _link_solo_colorati(pagina):
    """
    Link in mezzo a un testo senza sottolineatura né bordo. La regola di axe li
    accetta se hanno lo stesso colore del testo, cioè se non si vedono affatto.
    """
    html = pagina.evaluate("""
        [...document.querySelectorAll('p a, li a, label a')].filter(link => {
            const testo = link.closest('p, li, label').textContent.trim();
            const stile = getComputedStyle(link);
            return testo !== link.textContent.trim()
                && !stile.textDecorationLine.includes('underline')
                && stile.borderBottomWidth === '0px';
        }).map(link => link.outerHTML)""")
    return {('link-solo-colorato', _elemento(link), 'manca la sottolineatura') for link in html}


def _elemento(html):
    """Tag con id, name e classi: il testo e le date cambiano a ogni giro."""
    apertura = re.match(r'<[^>]*>', html).group()
    tag = re.match(r'<[\w-]+', apertura).group()
    return ' '.join([tag, *re.findall(r'\b(?:id|name|class)="[^"]*"', apertura)])


def _controlla(pagina):
    """Esegue axe: insieme di (regola, elemento, motivo) e numero di testi misurati."""
    if not pagina.evaluate('!!window.axe'):
        pagina.add_script_tag(path=str(AXE))
    esito = pagina.evaluate(
        """([livelli, regole]) => axe.run(document, {
            runOnly: {type: 'tag', values: livelli},
            rules: Object.fromEntries(regole.map(regola => [regola, {enabled: true}]))})""",
        [REGOLE, REGOLE_WAGTAIL])
    trovate = {
        (regola['id'], _elemento(nodo['html']),
         (nodo['any'] or nodo['all'] or nodo['none'])[0]['message'])
        for regola in esito['violations'] for nodo in regola['nodes']
    }
    misurati = sum(
        len(regola['nodes']) for regola in esito['violations'] + esito['passes']
        if regola['id'] == 'color-contrast')
    return trovate, misurati


@pytest.mark.parametrize('nome', PAGINE)
def test_violazioni_axe(sito, pagina, nome):
    if nome in ('403', '500'):
        _simula_errore(pagina, sito, nome)

    trovate = set()
    for larghezza in LARGHEZZE:
        pagina.context.clear_cookies()
        pagina.set_viewport_size({'width': larghezza, 'height': 850})
        _apri(pagina, sito + PAGINE[nome])
        for passo in (_mostra_banner, _chiudi_banner, _prepara):
            passo(pagina, nome)
            nuove, misurati = _controlla(pagina)
            assert misurati, f'{nome} a {larghezza}px: nessun contrasto misurato'
            trovate |= nuove | _link_solo_colorati(pagina)

    conteggi = Counter(regola for regola, _, _ in trovate)
    elenco = '\n'.join(' | '.join(violazione) for violazione in sorted(trovate))
    assert conteggi == AMMESSE.get(nome, {}), (
        f'Se le violazioni di "{nome}" sono aumentate vanno corrette; '
        f'se sono diminuite va abbassato il numero in AMMESSE.\n{elenco}')


@pytest.mark.parametrize('percorso', ['/prenota/', '/domiciliazioni/', '/search/', '/articoli/'])
def test_segnaposto_leggibili(sito, pagina, percorso):
    """axe non guarda i testi di esempio dentro i campi, che stanno sul bianco."""
    _apri(pagina, sito + percorso)
    colori = pagina.evaluate("""
        [...document.querySelectorAll('main [placeholder]')].map(
            campo => getComputedStyle(campo, '::placeholder').color)""")
    assert colori
    for colore in set(colori):
        esadecimale = '#{:02x}{:02x}{:02x}'.format(*map(int, re.findall(r'\d+', colore)[:3]))
        assert colore.startswith('rgb(') and contrast(esadecimale, '#ffffff') >= MIN_CONTRAST
