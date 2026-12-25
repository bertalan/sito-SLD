"""
Parti comuni alle email e agli inviti di calendario di prenotazioni e domiciliazioni.
"""
import logging
import re

from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

# Tranne \n, che nei testi lunghi è un a capo vero
_CONTROL_CHARS = re.compile(r'[\x00-\x09\x0b-\x1f\x7f-\x9f]')


def one_line(text):
    """
    Un dato del cliente per l'oggetto o il nome di un file: Django rifiuta di spedire
    un'intestazione con un a capo.
    """
    return ' '.join(_CONTROL_CHARS.sub(' ', text).split())


def get_studio():
    """
    Dati dello studio, solo da Impostazioni Studio: un campo vuoto resta vuoto e chi lo
    usa lo omette. I valori STUDIO_* di settings.py sono esempi e ai clienti non vanno.
    """
    from sld_project.models import SiteSettings

    studio = SiteSettings.get_current().get_contact_dict()
    studio['studio_name'] = studio['studio_name'] or 'Studio Legale'
    # Chi firma: l'avvocato oppure, come negli articoli, lo studio
    studio['signed_by'] = studio['lawyer_name'] or studio['studio_name']
    studio['phone'] = studio['phone'] or studio['mobile_phone']
    # A chi risponde il cliente
    studio['reply_to'] = [studio['email']] if studio['email'] else None
    return studio


def studio_inbox(own_field=None):
    """
    L'indirizzo che riceve gli avvisi del sito, che i clienti non devono vedere: non è fra
    i dati di get_studio(). `own_field` è il campo dedicato a quel tipo di avviso: se è vuoto
    vale alert_email. L'email visibile ai clienti non si usa mai.
    """
    from sld_project.models import SiteSettings

    studio = SiteSettings.get_current()
    address = (own_field and getattr(studio, own_field)) or studio.alert_email
    if not address:
        error = ('Avvisi allo studio non inviati: manca "Email che riceve gli avvisi del sito" '
                 'in Impostazioni > Impostazioni Studio > Email')
        # Chi spedisce registra solo il tipo degli errori: il testo va scritto qui
        logger.error(error)
        raise ImproperlyConfigured(error)
    return address


def labelled(label, value):
    """"Tel: 0832…", oppure niente se il valore manca."""
    return f'{label}: {value}' if value else ''


def paragraph(title, *lines):
    """Un paragrafo con le sole righe compilate. Se non ne resta nessuna sparisce col titolo."""
    lines = [line for line in lines if line]
    return '\n'.join([title, *lines]) + '\n\n' if lines else ''


def contact_lines(studio):
    return [labelled('Tel', studio['phone']), labelled('Email', studio['email'])]


def signature(studio):
    return '\n'.join(filter(None, [
        studio['signed_by'],
        studio['address'],
        labelled('Email', studio['email']),
        labelled('PEC', studio['email_pec']),
        labelled('Tel', studio['phone']),
        labelled('Web', studio['website']),
    ]))


def escape_ical(text):
    """Un testo per il calendario. Un a capo lasciato com'è inizierebbe un altro campo."""
    text = _CONTROL_CHARS.sub(' ', text.replace('\r\n', '\n').replace('\r', '\n'))
    return text.replace('\\', '\\\\').replace('\n', '\\n').replace(',', '\\,').replace(';', '\\;')


def ical_name(name):
    """Un nome per il parametro CN: fra virgolette, dove \\ non fa da escape."""
    return '"' + one_line(name).replace('"', "'") + '"'


def invitation_lines(studio, uid):
    """
    UID, METHOD e ORGANIZER di un file calendario. Senza l'email dello studio nessuno
    invita: resta un evento da aggiungere al calendario.
    """
    if studio['website']:
        uid = f"{uid}@{studio['website'].replace('www.', '')}"
    if not studio['email']:
        return f'UID:{uid}', '', ''
    return f'UID:{uid}', 'METHOD:REQUEST\n', f"ORGANIZER;CN={ical_name(studio['studio_name'])}:mailto:{studio['email']}\n"
