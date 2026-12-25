"""Le icone le disegna lucide nel browser: senza, il pulsante del menu sul telefono non si vede."""
import pytest

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.mark.parametrize('percorso', ['/', '/contatti/', '/prenota/', '/articoli/', '/pagina-inesistente/'])
def test_icone_disegnate_sul_telefono(sito, pagina, percorso):
    errori = []
    pagina.on('pageerror', lambda errore: errori.append(str(errore)))
    pagina.set_viewport_size({'width': 390, 'height': 844})
    pagina.goto(sito + percorso, wait_until='load')

    # Il pulsante del menu non dipende dalla rete, le altre icone sì
    assert pagina.locator('#mobile-toggle svg').is_visible()
    if not pagina.evaluate('!!window.lucide'):
        pytest.skip('lucide (unpkg.com) non raggiungibile')
    assert errori == []
    # Quelle rimaste <i> non esistono (più) in lucide: al loro posto non si vede nulla
    assert pagina.evaluate("[...document.querySelectorAll('i[data-lucide]')].map(i => i.dataset.lucide)") == []


def test_icone_social_non_coperte(sito, pagina):
    """I pulsanti fissi in basso a destra non stanno sopra ai link social."""
    pagina.set_viewport_size({'width': 1280, 'height': 800})
    pagina.goto(sito + '/contatti/', wait_until='load')
    pagina.evaluate("document.getElementById('cookie-banner')?.remove(); scrollTo(0, document.body.scrollHeight)")
    assert pagina.evaluate("""
        [...document.querySelectorAll('footer a[aria-label^="Seguici"]')].map(a => {
            const r = a.getBoundingClientRect();
            return a.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
        })""") == [True, True, True]
