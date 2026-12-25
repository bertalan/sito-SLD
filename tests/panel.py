"""
Il pannello di Wagtail come lo usa lo studio: si apre una pagina, si legge, si
compila il modulo che contiene e lo si invia.

I test guardano testi, collegamenti e nomi dei campi, mai classi CSS o struttura
dell'HTML: devono valere prima e dopo un aggiornamento di Wagtail.
"""
import json
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from django.contrib.auth.models import User
from django.urls import reverse

from tests.network import NoExternalCallsMixin


class PanelPage:

    def __init__(self, response):
        request = response.request
        self.response = response
        self.url = request['PATH_INFO'] + (f"?{request['QUERY_STRING']}" if request['QUERY_STRING'] else '')
        self.soup = BeautifulSoup(response.content, 'html.parser')
        self.text = ' '.join(self.soup.get_text(' ').split())

    @property
    def links(self):
        """I collegamenti, come coppie (testo, indirizzo)."""
        return [(' '.join(a.get_text(' ').split()), urljoin(self.url, a['href']))
                for a in self.soup.find_all('a', href=True)]

    def link(self, text):
        """Dove porta il collegamento con questo testo, o None."""
        return next((href for label, href in self.links if text in label), None)

    def rows(self, edit_url_name):
        """Le chiavi degli oggetti in lista, nell'ordine in cui si vedono."""
        prefix, suffix = reverse(edit_url_name, args=[0]).split('0')
        keys = [href.split('?')[0].removeprefix(prefix).removesuffix(suffix)
                for _, href in self.links if href.startswith(prefix)]
        return [int(key) for key in dict.fromkeys(keys)]

    def form(self, field):
        """Il modulo con questo campo: (indirizzo, valori), come li manderebbe il browser."""
        form = self.soup.find(attrs={'name': field}).find_parent('form')
        data = {}
        for control in form.find_all(['input', 'select', 'textarea']):
            name, kind = control.get('name'), control.get('type')
            if (not name or '__prefix__' in name or control.has_attr('disabled')
                    or kind in ('file', 'submit', 'button')
                    or kind in ('checkbox', 'radio') and not control.has_attr('checked')):
                continue
            if control.name == 'select':
                options = control.find_all('option')
                values = [option['value'] for option in options if option.has_attr('selected')]
                if not values and options and not control.has_attr('multiple'):
                    values = [options[0]['value']]
            elif control.name == 'textarea':
                # Django va a capo dopo il tag e il browser ignora quella riga
                values = [control.get_text().removeprefix('\r').removeprefix('\n')]
            else:
                values = [control.get('value', 'on' if kind in ('checkbox', 'radio') else '')]
            data.setdefault(name, []).extend(values)
        return urljoin(self.url, form.get('action') or ''), data


class PanelMixin(NoExternalCallsMixin):
    """Lo studio è entrato nel pannello; se una pagina chiama l'esterno il test fallisce."""

    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_superuser('studio'))

    def open(self, url, data=None):
        return self.read(self.client.get(url, data, follow=True))

    def read(self, response):
        self.assertEqual(response.status_code, 200)
        return PanelPage(response)

    def fill(self, page, field, **changes):
        """Invia il modulo con questo campo: cambiano solo i valori indicati."""
        url, data = page.form(field)
        return self.read(self.client.post(url, {**data, **changes}, follow=True))

    def menu(self):
        """Le voci del menu laterale: etichetta → indirizzo, o le voci del sottomenu."""
        page = self.open(reverse('wagtailadmin_home'))
        props = next(json.loads(script.string) for script in page.soup.find_all('script', type='application/json')
                     if 'Prenotazioni' in json.dumps(json.loads(script.string)))
        return _entries(props)


def _entries(node):
    """Cerca nei dati del menu tutto ciò che ha un'etichetta, comunque sia annidato."""
    if isinstance(node, dict):
        return _entries(list(node.values()))
    entries = {}
    if isinstance(node, list):
        head = node[0] if node else None
        if isinstance(head, dict) and 'label' in head:
            return {head['label']: head.get('url') or _entries(node[1:])}
        for child in node:
            entries.update(_entries(child))
    return entries
