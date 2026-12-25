"""
Pagina ingrandita dal browser, dimensione dei bersagli e focus sempre in vista.

Lo zoom si prova restringendo la finestra: uno schermo di 1280x1024 al 400% ha
320x256 pixel CSS, al 200% ne ha 640x512.
"""
import pytest

from tests.a11y.test_axe import AXE, _apri, _chiudi_banner, _ferma, _mostra_banner, _prepara

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

PAGINE = ['/', '/prenota/', '/contatti/', '/domiciliazioni/', '/aree-attivita/', '/aree-attivita/famiglia/',
          '/articoli/', '/articoli/guida/', '/search/?query=divorzio', '/privacy/',
          '/prenota/richiesta-ricevuta/', '/pagina-inesistente/']
ZOOM = {'400%': (320, 256), '200%': (640, 512)}
SCHERMI = {**ZOOM, 'computer': (1280, 800), 'telefono': (390, 780)}

# Testi e comandi che escono dalla finestra, o che un contenitore taglia senza far scorrere
TAGLIATI = """() => {
    const visibile = e => e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})
        && !e.closest('.sr-only, [aria-hidden=true], svg, .leaflet-container');
    const testo = e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
    const nome = e => `${e.tagName} ${e.id || e.className} "${e.textContent.trim().slice(0, 30)}"`;
    return [...document.querySelectorAll('body *')].filter(visibile).filter(e => {
        if (!testo(e) && !e.matches('button, a, input:not([type=hidden]), select, textarea, img')) return false;
        const r = e.getBoundingClientRect();
        if (!r.width) return false;
        if (r.right > innerWidth + 1 || r.left < -1) return true;
        for (let c = e; c && c !== document.body; c = c.parentElement) {
            const stile = getComputedStyle(c), q = c.getBoundingClientRect();
            if (c.matches('input, textarea, select')) continue;
            if (stile.overflowX === 'hidden' && (r.right > q.right + 1 || c === e && c.scrollWidth > c.clientWidth + 1)) return true;
            if (stile.overflowY === 'hidden' && (r.bottom > q.bottom + 1 || c === e && c.scrollHeight > c.clientHeight + 1)) return true;
        }
        return false;
    }).map(nome);
}"""

# Punti dell'elemento a fuoco che si vedono davvero. Dove il campo vero è nascosto conta il suo riquadro
IN_VISTA = """() => {
    const e = document.activeElement;
    if (!e || e === document.body) return null;
    const bersaglio = e.matches('.peer.sr-only') ? e.nextElementSibling : e;
    let visti = 0;
    for (const r of bersaglio.getClientRects()) for (const fx of [.05, .5, .95]) for (const fy of [.1, .5, .9]) {
        const sopra = document.elementFromPoint(r.x + r.width * fx, r.y + r.height * fy);
        if (sopra && (bersaglio.contains(sopra) || sopra.contains(bersaglio))) visti++;
    }
    const r = bersaglio.getBoundingClientRect();
    return {nome: `${e.tagName} ${e.id || e.name || e.getAttribute('aria-label') || e.textContent.trim().slice(0, 40)}`,
            dove: [r.x, r.y, r.width, r.height].map(Math.round), visti};
}"""


def _arriva(pagina, indirizzo, schermo):
    larghezza, altezza = SCHERMI[schermo]
    pagina.set_viewport_size({'width': larghezza, 'height': altezza})
    _apri(pagina, indirizzo)


@pytest.mark.parametrize('zoom', ZOOM)
@pytest.mark.parametrize('percorso', PAGINE)
def test_ingrandita_non_scorre_di_lato_e_non_taglia(sito, pagina, percorso, zoom):
    """WCAG 1.4.10 e 1.4.4."""
    _arriva(pagina, sito + percorso, zoom)
    _mostra_banner(pagina, percorso)
    assert pagina.evaluate(TAGLIATI) == []
    _chiudi_banner(pagina, percorso)
    if percorso == '/prenota/':
        _prepara(pagina, 'prenota, orario scelto')
        pagina.set_input_files('#file-input', {
            'name': 'procura_alle_liti_firmata_digitalmente_dal_cliente.pdf',
            'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4'})
    assert pagina.evaluate(TAGLIATI) == []
    assert pagina.evaluate('document.documentElement.scrollWidth - innerWidth') <= 0


@pytest.mark.parametrize('schermo', ['400%', 'telefono', 'computer'])
@pytest.mark.parametrize('percorso', PAGINE)
def test_bersagli_abbastanza_grandi(sito, pagina, percorso, schermo):
    """WCAG 2.5.8: 24x24 pixel, oppure abbastanza lontani dagli altri."""
    _arriva(pagina, sito + percorso, schermo)
    pagina.evaluate(AXE.read_text())
    piccoli = "async () => (await axe.run(document, {runOnly: ['target-size']})).violations" \
              ".flatMap(v => v.nodes.map(n => n.html.slice(0, 150)))"
    _mostra_banner(pagina, percorso)
    trovati = pagina.evaluate(piccoli)
    _chiudi_banner(pagina, percorso)
    if percorso == '/prenota/':
        _prepara(pagina, 'prenota, orario scelto')
        pagina.set_input_files('#file-input', [
            {'name': f'{n}.pdf', 'mimeType': 'application/pdf', 'buffer': b'%PDF-1.4'} for n in range(3)])
    trovati += pagina.evaluate(piccoli)
    if schermo != 'computer':
        pagina.evaluate("document.getElementById('mobile-toggle').click()")
        _ferma(pagina)
        trovati += pagina.evaluate(piccoli)
    assert trovati == []


@pytest.mark.parametrize('cookie', ['banner aperto', 'banner chiuso'])
@pytest.mark.parametrize('schermo', SCHERMI)
@pytest.mark.parametrize('percorso', PAGINE)
def test_focus_mai_coperto(sito, pagina, percorso, schermo, cookie):
    """WCAG 2.4.11: né dalla barra in alto, né dal banner dei cookie, né dai pulsanti fissi."""
    _arriva(pagina, sito + percorso, schermo)
    _tab_sempre_in_vista(pagina, percorso, cookie)


@pytest.mark.parametrize('cookie', ['banner aperto', 'banner chiuso'])
@pytest.mark.parametrize('schermo', ['200%', 'computer', 'telefono'])
@pytest.mark.parametrize('percorso', ['/', '/prenota/', '/domiciliazioni/'])
def test_focus_mai_coperto_con_il_testo_grande(sito, pagina, percorso, schermo, cookie):
    pagina.goto(sito + percorso, wait_until='commit')
    pagina.evaluate("""localStorage.setItem('a11y_preferences', '{"fontSize": 200}')""")
    _arriva(pagina, sito + percorso, schermo)
    _tab_sempre_in_vista(pagina, percorso, cookie)


def _tab_sempre_in_vista(pagina, percorso, cookie):
    _mostra_banner(pagina, percorso)
    if cookie == 'banner chiuso':
        _chiudi_banner(pagina, percorso)
        pagina.wait_for_function(
            "getComputedStyle(document.getElementById('cookie-banner')).visibility === 'hidden'")
    coperti, visitati = [], 0
    for tasto in ('Tab', 'Shift+Tab'):
        for _ in range(120):
            pagina.keyboard.press(tasto)
            stato = pagina.evaluate(IN_VISTA)
            if stato is None:
                break
            visitati += 1
            if not stato['visti']:
                coperti.append((tasto, stato['nome'], stato['dove']))
    assert visitati > 5
    assert not coperti, '\n'.join(map(str, coperti))


def test_chi_usa_il_mouse_non_vede_salti(sito, pagina):
    """Lo spazio tenuto per chi usa Tab non sposta la pagina sotto il dito o il cursore."""
    _arriva(pagina, sito + '/prenota/', 'computer')
    _chiudi_banner(pagina, '/prenota/')
    # Il campo sta appena dentro la finestra, dove con Tab la pagina scorrerebbe
    pagina.evaluate("scrollTo(0, scrollY + document.getElementById('phone').getBoundingClientRect().bottom - innerHeight + 5)")
    prima = pagina.evaluate('scrollY')
    campo = pagina.locator('#phone').bounding_box()
    pagina.mouse.click(campo['x'] + 20, campo['y'] + 20)
    assert pagina.evaluate("document.activeElement.id") == 'phone'
    assert pagina.evaluate('scrollY') == prima

    _apri(pagina, sito + '/#about')
    assert abs(pagina.evaluate("document.getElementById('about').getBoundingClientRect().top")) < 2


def test_i_controlli_dei_bersagli_misurano_qualcosa(sito, pagina):
    """La regola di axe è spenta di suo: se smettesse di girare il test sopra passerebbe a vuoto."""
    _arriva(pagina, sito + '/prenota/', 'telefono')
    pagina.evaluate(AXE.read_text())
    assert pagina.evaluate(
        "async () => (await axe.run(document, {runOnly: ['target-size']})).passes.flatMap(v => v.nodes).length") > 10
