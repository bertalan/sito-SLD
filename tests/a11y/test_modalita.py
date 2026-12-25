"""
Il sito resta usabile con ogni opzione del pannello Accessibilità.

I clic sono del mouse, nel punto in cui l'elemento si vede. Un click() da
JavaScript, o quello di Playwright che prima scorre la pagina, riuscirebbe anche
su un pulsante fuori dallo schermo e nasconderebbe proprio questi errori.
"""
import json

import pytest

from sld_project.colors import contrast
from tests.a11y.test_axe import AXE, _apri, _ferma

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

SCHERMI = {'computer': (1280, 800), 'telefono': (390, 780), 'telefono girato': (780, 360)}

# Opzione -> pulsanti del pannello da premere
MODI = {
    'nessuna': [],
    'alto contrasto': ['[data-a11y-action="contrast-high"]'],
    'contrasto invertito': ['[data-a11y-action="contrast-inverted"]'],
    'evidenzia link': ['[data-a11y-toggle="highlight-links"]'],
    'focus potenziato': ['[data-a11y-toggle="enhanced-focus"]'],
    'senza animazioni': ['[data-a11y-toggle="reduce-motion"]'],
    'lettura': ['[data-a11y-toggle="reading-mode"]'],
    'cursore grande': ['[data-a11y-toggle="large-cursor"]'],
    'testo 200%': ['[data-a11y-action="font-increase"]'] * 10,
}
MODI['tutte insieme'] = [
    pulsante for nome in (
        'contrasto invertito', 'evidenzia link', 'focus potenziato',
        'senza animazioni', 'lettura', 'cursore grande', 'testo 200%',
    ) for pulsante in MODI[nome]
]

PREFERENZE = {
    'nessuna': {},
    'alto contrasto': {'contrast': 'high'},
    'contrasto invertito': {'contrast': 'inverted'},
    'evidenzia link': {'highlightLinks': True},
    'lettura': {'readingMode': True},
    'testo 200%': {'fontSize': 200},
    'alto e link': {'contrast': 'high', 'highlightLinks': True},
}

# Che cosa c'è sullo schermo nel punto centrale dell'elemento
COLPITO = """selettore => {
    const e = document.querySelector(selettore), r = e.getBoundingClientRect();
    const x = r.x + r.width / 2, y = r.y + r.height / 2;
    if (!r.width || getComputedStyle(e).visibility === 'hidden') return 'nascosto';
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) return `fuori schermo (${x}, ${y})`;
    const sopra = document.elementFromPoint(x, y);
    return e.contains(sopra) ? 'ok' : `coperto da ${sopra?.id || sopra?.className}`;
}"""


def _clic(pagina, selettore):
    """Clic del mouse, senza scorrere la pagina: l'elemento deve già vedersi."""
    assert pagina.evaluate(COLPITO, selettore) == 'ok', selettore
    r = pagina.locator(selettore).bounding_box()
    pagina.mouse.click(r['x'] + r['width'] / 2, r['y'] + r['height'] / 2)


def _posizione_ferma(pagina):
    """I pulsanti si spostano in base al banner, con un'animazione."""
    pagina.wait_for_timeout(150)
    _ferma(pagina)


def _arriva(pagina, indirizzo, schermo, preferenze=None):
    pagina.set_viewport_size(dict(zip(('width', 'height'), SCHERMI[schermo])))
    pagina.goto(indirizzo, wait_until='commit')
    pagina.evaluate("""p => p ? localStorage.setItem('a11y_preferences', JSON.stringify(p))
                              : localStorage.clear()""", preferenze)
    _apri(pagina, indirizzo)


def _aspetta_banner(pagina):
    pagina.wait_for_function(
        "!document.getElementById('cookie-banner').classList.contains('translate-y-full')")
    _posizione_ferma(pagina)


@pytest.mark.parametrize('schermo', SCHERMI)
@pytest.mark.parametrize('modo', MODI)
def test_dal_pannello_al_consenso(sito, pagina, modo, schermo):
    """Il percorso segnalato: scelgo un'opzione, poi rispondo sui cookie."""
    _arriva(pagina, sito + '/', schermo)
    _aspetta_banner(pagina)
    pagina.mouse.wheel(0, 400)
    pagina.wait_for_function('scrollY > 100')

    _clic(pagina, '#a11y-toggle')
    _posizione_ferma(pagina)
    prima = pagina.evaluate('scrollY')
    for pulsante in MODI[modo]:
        # Dentro il pannello si può scorrere
        pagina.locator(pulsante).evaluate("e => e.scrollIntoView({block: 'nearest'})")
        _clic(pagina, pulsante)
    _posizione_ferma(pagina)
    if modo == 'alto contrasto':
        assert pagina.evaluate('scrollY') == prima, 'la pagina è saltata'

    # Barra e pannello restano al loro posto nella finestra
    assert pagina.evaluate("document.getElementById('nav').getBoundingClientRect().top") == 0
    _clic(pagina, '#a11y-close')
    _posizione_ferma(pagina)
    assert pagina.evaluate(COLPITO, '#a11y-toggle') == 'ok'

    _clic(pagina, '#cookie-settings-btn')
    _posizione_ferma(pagina)
    assert pagina.evaluate(COLPITO, '#cookie-save-btn') == 'ok'
    assert pagina.evaluate(COLPITO, '#a11y-toggle') == 'ok'
    # Come il pannello, anche il banner può scorrere al suo interno
    pagina.locator('#cookie-settings-btn').evaluate("e => e.scrollIntoView({block: 'nearest'})")
    _clic(pagina, '#cookie-settings-btn')
    _posizione_ferma(pagina)
    assert pagina.evaluate(COLPITO, '#cookie-reject-btn') == 'ok'
    _clic(pagina, '#cookie-accept-btn')

    consenso = [c for c in pagina.context.cookies() if c['name'] == 'cookie_consent']
    assert len(consenso) == 1
    # Chiuso vuol dire chiuso: né in fondo alla pagina né con il tasto Tab
    _posizione_ferma(pagina)
    pagina.evaluate('scrollTo(0, document.documentElement.scrollHeight)')
    pagina.wait_for_function(
        "getComputedStyle(document.getElementById('cookie-banner')).visibility === 'hidden'")
    assert pagina.evaluate(COLPITO, '#a11y-toggle') == 'ok'


@pytest.mark.parametrize('modo', MODI)
def test_menu_del_telefono(sito, pagina, modo):
    """Il menu si apre sullo schermo anche dopo aver fatto scorrere la pagina."""
    _arriva(pagina, sito + '/', 'telefono')
    _aspetta_banner(pagina)
    pagina.evaluate("s => s.forEach(b => document.querySelector(b).click())",
                    ['#cookie-reject-btn'] + MODI[modo])
    pagina.mouse.wheel(0, 900)
    pagina.wait_for_function('scrollY > 500')
    _ferma(pagina)

    _clic(pagina, '#mobile-toggle')
    _ferma(pagina)
    assert pagina.evaluate(COLPITO, '#mobile-close') == 'ok'
    assert pagina.evaluate(COLPITO, '#mobile-menu a[href="/contatti/"]') == 'ok'
    _clic(pagina, '#mobile-close')
    pagina.wait_for_function(
        "getComputedStyle(document.getElementById('mobile-menu')).visibility === 'hidden'")


@pytest.mark.parametrize('modo', PREFERENZE)
def test_scelte_del_calendario_riconoscibili(sito, pagina, modo):
    """Giorno e ora scelti si distinguono dagli altri, e i giorni liberi da quelli chiusi."""
    _arriva(pagina, sito + '/prenota/', 'computer', PREFERENZE[modo])
    pagina.evaluate("document.querySelector('.date-btn') || renderCalendar(1)")
    pagina.evaluate("document.querySelector('.date-btn').click()")
    pagina.locator('.time-btn').first.wait_for()
    pagina.evaluate("document.querySelector('.time-btn').click()")
    pagina.mouse.move(2, 2)
    _ferma(pagina)

    stile = """s => { const c = getComputedStyle(document.querySelector(s));
                      return [c.backgroundColor, c.color]; }"""
    giorno, ora = '.date-btn', '.time-btn'
    # Lo stile di un elemento non scelto: si toglie la scelta da una copia
    libero = """s => { const e = document.querySelector(s), k = e.cloneNode(true);
        k.classList.remove('bg-brand-accent', 'text-brand-white', 'border-brand-accent');
        e.parentNode.append(k); const c = getComputedStyle(k);
        const v = [c.backgroundColor, c.color]; k.remove(); return v; }"""
    assert pagina.evaluate(stile, giorno)[0] != pagina.evaluate(libero, giorno)[0]
    assert pagina.evaluate(stile, ora)[0] != pagina.evaluate(libero, ora)[0]
    assert pagina.evaluate(libero, giorno)[1] != pagina.evaluate(
        stile, '#calendar span.text-brand-gray-muted')[1]

    # In presenza o videochiamata: lo sfondo tenue non basta, i filtri lo cancellano
    riquadro = """v => { const c = getComputedStyle(
        document.querySelector(`input[value="${v}"]`).nextElementSibling);
        return [c.borderColor, c.outlineStyle]; }"""
    assert pagina.evaluate(riquadro, 'video') != pagina.evaluate(riquadro, 'in_person')


@pytest.mark.parametrize('percorso', [
    '/', '/prenota/', '/contatti/', '/domiciliazioni/', '/aree-attivita/',
    '/aree-attivita/famiglia/', '/articoli/', '/articoli/guida/', '/search/?query=divorzio',
])
@pytest.mark.parametrize('larghezza, testo', [(1280, 200), (820, 150), (768, 100), (390, 100), (390, 150), (390, 200)])
def test_testo_grande_senza_scorrere_di_lato(sito, pagina, percorso, larghezza, testo):
    """WCAG 1.4.4 e 1.4.10: il testo ingrandito non esce dallo schermo."""
    SCHERMI['su misura'] = (larghezza, 800)
    _arriva(pagina, sito + percorso, 'su misura', {'fontSize': testo})
    _posizione_ferma(pagina)
    assert pagina.evaluate('document.documentElement.scrollWidth - innerWidth') <= 0
    # Le voci della barra non si sovrappongono, non escono e stanno nella sua altezza
    assert pagina.evaluate("""() => {
        const barra = document.getElementById('nav').getBoundingClientRect();
        const voci = [...document.querySelectorAll('#nav a, #mobile-toggle')]
            .filter(e => e.offsetWidth).map(e => [e.textContent.trim(), e.getBoundingClientRect()]);
        return voci.filter(([, r], i) => r.right > innerWidth || r.top < 0 || r.bottom > barra.bottom
            || (i && r.left < voci[i - 1][1].right)).map(([nome]) => nome);
    }""") == []
    # Il titolo non finisce sotto la barra
    assert pagina.evaluate("""document.querySelector('main h1').getBoundingClientRect().top
        >= document.getElementById('nav').getBoundingClientRect().bottom""")
    # I giorni del calendario restano su una riga e dentro il loro riquadro
    assert pagina.evaluate("""() => {
        const riquadro = document.getElementById('calendar')?.getBoundingClientRect();
        return [...document.querySelectorAll('#calendar .grid > *')].filter(e => {
            const testo = document.createRange(); testo.selectNodeContents(e);
            return testo.getClientRects().length > 1 || testo.getBoundingClientRect().right > riquadro.right;
        }).map(e => e.textContent);
    }""") == []


def _invertito(esadecimale):
    """Il colore dopo invert(1) hue-rotate(180deg), con la matrice della specifica CSS."""
    r, g, b = (255 - int(esadecimale[i:i + 2], 16) for i in (1, 3, 5))
    righe = ((-.574, 1.43, .144), (.426, .43, .144), (.426, 1.43, -.856))
    return '#' + ''.join(
        f'{min(255, max(0, round(x * r + y * g + z * b))):02x}' for x, y, z in righe)


@pytest.mark.parametrize('percorso', ['/', '/prenota/', '/contatti/'])
def test_contrasto_con_i_colori_invertiti(sito, pagina, percorso):
    """axe legge i colori prima del filtro CSS: qui si calcolano quelli che si vedono."""
    _arriva(pagina, sito + percorso, 'computer', PREFERENZE['contrasto invertito'])
    _ferma(pagina)
    pagina.evaluate(AXE.read_text())
    esito = pagina.evaluate("axe.run('main', {runOnly: ['color-contrast']})")
    testi = [n for gruppo in ('violations', 'passes') for v in esito[gruppo] for n in v['nodes']
             if n['any'] and (n['any'][0]['data'] or {}).get('fgColor')]
    assert testi
    assert [n['html'][:120] for n in testi for d in [n['any'][0]['data']]
            if contrast(_invertito(d['fgColor']), _invertito(d['bgColor']))
            < float(d['expectedContrastRatio'].split(':')[0])] == []


@pytest.mark.parametrize('modo', ['evidenzia link', 'lettura', 'alto contrasto', 'alto e link'])
@pytest.mark.parametrize('percorso', ['/', '/prenota/', '/contatti/', '/articoli/guida/'])
def test_contrasto_dei_testi(sito, pagina, modo, percorso):
    """Banner cookie e pannello compresi. axe non vede i filtri CSS, solo i colori."""
    _arriva(pagina, sito + percorso, 'computer', PREFERENZE[modo])
    _aspetta_banner(pagina)
    pagina.evaluate("""() => { document.getElementById('cookie-settings-btn').click();
                               document.getElementById('a11y-toggle').click(); }""")
    _posizione_ferma(pagina)
    pagina.evaluate(AXE.read_text())
    esito = pagina.evaluate("axe.run(document, {runOnly: ['color-contrast']})")
    assert [n['html'][:120] for v in esito['violations'] for n in v['nodes']] == []


@pytest.mark.parametrize('percorso', ['/', '/prenota/', '/domiciliazioni/'])
def test_titoli_sul_telefono(sito, pagina, percorso):
    """Senza opzioni il titolo ha la misura del sito; con A+ cresce e non si riduce mai."""
    misure = []
    for testo in (100, 110, 150, 200):
        _arriva(pagina, sito + percorso, 'telefono', {'fontSize': testo})
        misure.append(pagina.evaluate(
            "parseFloat(getComputedStyle(document.querySelector('main h1')).fontSize)"))
    assert misure[0] == {'/': 30, '/prenota/': 48, '/domiciliazioni/': 36}[percorso]
    assert misure == sorted(misure)


@pytest.mark.parametrize('testo', [100, 150, 200])
def test_orari_su_una_riga(sito, pagina, testo):
    """Sul telefono un orario non si spezza in "1 / 6: / 00"."""
    _arriva(pagina, sito + '/prenota/', 'telefono', {'fontSize': testo})
    pagina.evaluate("document.querySelector('.date-btn') || renderCalendar(1)")
    pagina.evaluate("document.querySelector('.date-btn').click()")
    pagina.locator('.time-btn').first.wait_for()
    pagina.evaluate("document.querySelector('.time-btn').click()")
    assert pagina.evaluate("""[...document.querySelectorAll('.time-btn, .duration-btn > *')].filter(e => {
        const testo = document.createRange(); testo.selectNodeContents(e);
        return testo.getClientRects().length > 1;
    }).map(e => e.textContent)""") == []


def test_focus_visibile_sui_link_evidenziati(sito, pagina):
    """Con i link evidenziati, chi usa la tastiera vede ancora dove si trova."""
    _arriva(pagina, sito + '/contatti/', 'computer', PREFERENZE['evidenzia link'])
    contorno = "e => getComputedStyle(e).outline"
    link = pagina.locator('#nav a[href="/contatti/"]')
    prima = link.evaluate(contorno)
    pagina.keyboard.press('Tab')  # da qui il browser sa che si usa la tastiera
    link.focus()
    assert link.evaluate(contorno) != prima


def test_tab_salta_menu_e_banner_chiusi(sito, pagina):
    """Con Tab non si passa da elementi che non si vedono."""
    _arriva(pagina, sito + '/', 'computer')
    _aspetta_banner(pagina)
    pagina.evaluate("document.getElementById('cookie-reject-btn').click()")
    _posizione_ferma(pagina)
    visti = []
    for _ in range(40):
        pagina.keyboard.press('Tab')
        visti.append(pagina.evaluate(
            "document.activeElement.closest('#mobile-menu, #cookie-banner')?.id || ''"))
    assert set(visti) == {''}


def test_preferenze_applicate_prima_degli_script_esterni(sito, pagina):
    """La pagina non appare normale per poi cambiare quando la rete ha finito."""
    pagina.route('**/lucide@*', lambda route: None)  # non risponde mai
    pagina.set_viewport_size({'width': 1280, 'height': 800})
    pagina.goto(sito + '/', wait_until='commit')
    pagina.evaluate("p => localStorage.setItem('a11y_preferences', p)",
                    json.dumps(PREFERENZE['contrasto invertito']))
    pagina.goto(sito + '/', wait_until='commit')
    pagina.wait_for_function(
        "document.body?.classList.contains('a11y-contrast-inverted')", timeout=10_000)


# Colore del bordo e dei due sfondi, dentro e fuori, per ogni campo che si vede. Sono campi
# anche i riquadri a scelta e quello degli allegati, dove il controllo vero è nascosto
BORDI = """() => {
    const canali = c => { const n = c.match(/[\\d.]+/g).map(Number); return [...n.slice(0, 3), n[3] ?? 1]; };
    const sopra = (c, sotto) => c.slice(0, 3).map((v, i) => v * c[3] + sotto[i] * (1 - c[3]));
    const sfondo = e => {
        if (!e) return [255, 255, 255];
        const c = canali(getComputedStyle(e).backgroundColor);
        return c[3] === 1 ? c.slice(0, 3) : sopra(c, sfondo(e.parentElement));
    };
    const hex = c => '#' + c.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
    const campi = 'input:not([type=checkbox], .sr-only), select, textarea, .peer + div, .border-dashed';
    return [...document.querySelectorAll('main form :is(' + campi + ')')].filter(
        e => e.getClientRects().length && !e.closest('[aria-hidden=true]')
    ).map(e => {
        const c = canali(getComputedStyle(e).borderTopColor);
        return [e.name || e.textContent.trim().slice(0, 20), hex(sopra(c, sfondo(e))),
                hex(sfondo(e)), hex(sfondo(e.parentElement))];
    });
}"""


@pytest.mark.parametrize('modo', ['nessuna', 'alto contrasto', 'contrasto invertito', 'lettura'])
@pytest.mark.parametrize('percorso, quanti', [
    ('/prenota/', 17), ('/domiciliazioni/', 15), ('/articoli/', 1), ('/search/', 1)])
def test_bordi_dei_campi(sito, pagina, percorso, quanti, modo):
    """WCAG 1.4.11: dove comincia e finisce un campo si vede, 3:1 con quello che ha intorno."""
    _arriva(pagina, sito + percorso, 'computer', PREFERENZE[modo])
    if percorso == '/prenota/':
        pagina.evaluate('toggleInvoiceSection()')
    _ferma(pagina)
    visto = _invertito if modo == 'contrasto invertito' else str

    campi = pagina.evaluate(BORDI)
    assert len(campi) == quanti, campi
    assert [(nome, bordo) for nome, bordo, *sfondi in campi for sfondo in sfondi
            if contrast(visto(bordo), visto(sfondo)) < 3] == []
