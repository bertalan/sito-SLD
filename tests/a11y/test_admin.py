"""
Il pannello in un browser vero: quello che dipende dal JavaScript di Wagtail e del sito.

    python -m pytest tests/a11y/test_admin.py -n 4

I selettori sono ruoli ed etichette, così valgono anche dopo un aggiornamento di
Wagtail. Fuori dal sito non esce nulla: gli script dei CDN sono sostituiti.
"""
import re
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.utils import timezone
from playwright.sync_api import expect

from home.models import HomePage
from sld_project.models import SiteSettings
from tests.factories import AppointmentFactory, SiteSettingsFactory

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# Il minimo che le pagine chiedono agli script esterni. Il calendario finto scrive
# gli eventi ricevuti come collegamenti, preceduti dal nome della vista.
SCRIPT_ESTERNI = """
window.tailwind = {};
window.lucide = {createIcons() {}};
window.FullCalendar = {Calendar: class {
    constructor(elemento, opzioni) { Object.assign(this, {elemento, opzioni, vista: opzioni.initialView}); }
    changeView(vista) { this.vista = vista; this.render(); }
    render() {
        this.elemento.replaceChildren(this.vista, ...this.opzioni.events.map(evento =>
            Object.assign(document.createElement('a'), {href: evento.url, textContent: evento.title})));
    }
}};
"""


@pytest.fixture
def pannello(pagina, sito, settings):
    """Lo studio entra nel pannello. Alla fine nessuna pagina deve aver dato errori."""
    settings.WAGTAIL_ENABLE_UPDATE_CHECK = False
    errori = []

    def risposta(ricevuta):
        if ricevuta.status >= 400 and ricevuta.url.startswith(sito):
            errori.append(f'{ricevuta.status} {ricevuta.url}')

    def fallita(richiesta):
        # ERR_ABORTED: il browser ha cambiato pagina prima della risposta
        if richiesta.url.startswith(sito) and 'ERR_ABORTED' not in (richiesta.failure or ''):
            errori.append(f'{richiesta.failure} {richiesta.url}')

    def messaggio(scritto):
        if scritto.type == 'error' and scritto.location.get('url', '').startswith(sito):
            errori.append(f'console in {pagina.url}: {scritto.text}')

    def esterno(route):
        if route.request.resource_type == 'script':
            route.fulfill(body=SCRIPT_ESTERNI, content_type='text/javascript')
        else:
            route.abort()

    pagina.on('pageerror', lambda errore: errori.append(f'JavaScript in {pagina.url}: {errore}'))
    pagina.on('response', risposta)
    pagina.on('requestfailed', fallita)
    pagina.on('console', messaggio)
    pagina.route(lambda url: url.startswith('http') and not url.startswith(sito), esterno)

    User.objects.create_superuser('studio', password='prova')
    pagina.goto(sito + '/admin/')
    pagina.get_by_label('Nome utente').fill('studio')
    pagina.get_by_label('Password', exact=False).first.fill('prova')
    pagina.get_by_role('button', name='Accedi').click()
    expect(pagina.get_by_role('button', name='Prenotazioni')).to_be_visible()

    yield pagina
    assert errori == []


def _dal_menu(pannello, menu, voce):
    pannello.get_by_role('button', name=menu, exact=True).click()
    pannello.get_by_role('link', name=voce).click()


def test_voci_del_menu(pannello):
    for menu, voce, titolo in (
        ('Prenotazioni', 'Calendario', 'Calendario Studio'),
        ('Prenotazioni', 'Appuntamenti', 'Appuntamenti'),
        ('Prenotazioni', 'Verifica allineamento', 'Verifica Allineamento'),
        ('Prenotazioni', 'Regole disponibilità', 'Regole di disponibilità'),
        ('Prenotazioni', 'Date bloccate', 'Date bloccate'),
        ('Domiciliazioni', 'Richieste', 'Richieste domiciliazione'),
        ('Impostazioni', 'Impostazioni Studio', 'Impostazioni Studio'),
    ):
        _dal_menu(pannello, menu, voce)
        expect(pannello.get_by_role('heading', name=titolo).first).to_be_visible()


def test_pagina_modificata_e_pubblicata(pannello, sito):
    home = HomePage.objects.get()
    pannello.goto(f'{sito}/admin/pages/{home.pk}/edit/')
    pannello.get_by_label('Titolo Chi Siamo').fill('CHI SIAMO OGGI')
    testo = pannello.get_by_role('textbox').filter(has_text='Come funziona')
    testo.get_by_role('heading', name='Come funziona').click()
    pannello.keyboard.type('NOVITÀ')
    # L'editor copia il testo nel modulo dopo un attimo
    expect(pannello.locator('[name=about_text]')).to_have_value(re.compile('NOVITÀ'))

    pannello.get_by_role('button', name='Altre azioni').click()
    pannello.get_by_role('button', name='Pubblica', exact=True).click()
    expect(pannello.get_by_text(re.compile('pubblicat', re.I)).first).to_be_visible()

    pannello.goto(sito)
    expect(pannello.get_by_text('CHI SIAMO OGGI')).to_be_visible()
    expect(pannello.get_by_role('heading', name='NOVITÀ')).to_be_visible()
    # Il resto del testo passa dall'editor senza cambiare
    home.refresh_from_db()
    assert 'href="/contatti/"' in home.about_text


def test_colore_cambiato_in_impostazioni_studio(pannello, sito):
    SiteSettingsFactory()
    pannello.goto(sito + '/admin/settings/sld_project/sitesettings/')
    pannello.get_by_role('region', name='Colori').get_by_role('button').first.click()
    pannello.get_by_role('textbox', name=re.compile(r'^Colore Accento\*?$')).fill('#005a9c')

    pannello.get_by_role('button', name='Salva').click()
    expect(pannello.get_by_text(re.compile('Impostazioni Studio.*aggiornat', re.I)).first).to_be_visible()

    assert SiteSettings.get_current().color_accent == '#005a9c'
    pannello.goto(sito)
    accento = pannello.evaluate(
        "getComputedStyle(document.documentElement).getPropertyValue('--brand-accent').trim()")
    assert accento == '#005a9c'


def test_calendario(pannello):
    giorno = timezone.localdate() + timedelta(days=7)
    prenotazione = AppointmentFactory(date=giorno, confirmed=True, first_name='Carla')
    AppointmentFactory(date=giorno, lead=True, first_name='Bruno')

    _dal_menu(pannello, 'Prenotazioni', 'Calendario')

    calendario = pannello.locator('#calendar')
    expect(calendario).to_contain_text('dayGridMonth')
    for pulsante, vista in (('Settimana', 'timeGridWeek'), ('Giorno', 'timeGridDay'), ('Mese', 'dayGridMonth')):
        pannello.get_by_role('button', name=pulsante, exact=True).click()
        expect(calendario).to_contain_text(vista)
    expect(calendario.get_by_role('link', name='Bruno Verdi')).to_be_visible()
    calendario.get_by_role('link', name='Carla Verdi').click()
    expect(pannello).to_have_url(re.compile(f'/appointment/edit/{prenotazione.pk}/'))


def test_reinvia_email_dalla_lista(pannello):
    """Il pulsante compare quando si sceglie una riga: è il JavaScript della lista a comporre l'indirizzo."""
    SiteSettingsFactory()
    scelta, _ = AppointmentFactory.create_batch(2, confirmed=True)
    _dal_menu(pannello, 'Prenotazioni', 'Appuntamenti')

    riga = pannello.get_by_role('row').filter(has=pannello.locator(f'a[href*="/edit/{scelta.pk}/"]'))
    riga.get_by_role('checkbox').check()
    pannello.get_by_role('link', name='Reinvia email').click()
    expect(pannello.get_by_text(scelta.email)).to_be_visible()
    pannello.get_by_role('button', name='Sì, invia email').click()

    expect(pannello.get_by_role('heading', name='Appuntamenti').first).to_be_visible()
    clienti = {indirizzo for email in mail.outbox for indirizzo in email.to if '@example.com' in indirizzo}
    assert clienti == {scelta.email}
