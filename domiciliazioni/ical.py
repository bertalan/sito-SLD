"""
Generatore file iCal per udienze domiciliazioni.
"""
from datetime import datetime, timedelta
import hashlib

from django.utils import timezone
from django.utils.text import get_valid_filename

from sld_project.mail import escape_ical, get_studio, ical_name, invitation_lines


def generate_domiciliazione_ical(submission):
    """
    Genera un file iCal (.ics) per l'udienza di domiciliazione.
    Include reminder 1 giorno prima e 2 ore prima.
    """
    # Se non c'è ora, usa le 9:00 come default
    ora = submission.ora_udienza or datetime.strptime('09:00', '%H:%M').time()
    
    # Combina data e ora
    start_dt = datetime.combine(submission.data_udienza, ora)
    # Durata presunta udienza: 1 ora
    end_dt = start_dt + timedelta(hours=1)
    
    # Formatta per iCal (formato: YYYYMMDDTHHMMSS)
    def format_datetime(dt):
        return dt.strftime('%Y%m%dT%H%M%S')
    
    # UID univoco per l'evento
    uid = hashlib.sha256(
        f"dom-{submission.id}-{submission.data_udienza}-{submission.numero_rg}".encode()
    ).hexdigest()[:32]
    
    tribunale_display = submission.get_tribunale_display()
    
    # Location
    location = tribunale_display
    if submission.sezione:
        location += f" - {submission.sezione}"
    
    tipo_display = submission.get_tipo_udienza_display()
    
    # Recupera impostazioni studio
    studio = get_studio()
    uid, method, organizer = invitation_lines(studio, uid)
    signed_by = '\n'.join(filter(None, [studio['studio_name'], studio['phone'], studio['email']]))
    
    # Descrizione dettagliata
    description = f"""DOMICILIAZIONE - {tribunale_display}

R.G.: {submission.numero_rg}
Tipo: {tipo_display}
Giudice: {submission.giudice or 'Non specificato'}
Parti: {submission.parti_causa or 'Non specificate'}

AVVOCATO RICHIEDENTE:
{submission.nome_avvocato}
Email: {submission.email}
Tel: {submission.telefono or 'Non indicato'}
Ordine: {submission.ordine_appartenenza or 'Non indicato'}

ATTIVITÀ DA SVOLGERE:
{submission.attivita_richieste or 'Mera comparizione'}

NOTE:
{submission.note or 'Nessuna nota'}

---
{signed_by}"""
    
    numero_rg = escape_ical(submission.numero_rg)

    # Timestamp creazione
    dtstamp = timezone.now().strftime('%Y%m%dT%H%M%SZ')
    
    # Summary
    summary = f"Udienza {submission.numero_rg} - {tribunale_display}"
    
    ical_content = f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//{escape_ical(studio['studio_name'])}//Domiciliazioni//IT
CALSCALE:GREGORIAN
{method}BEGIN:VEVENT
{uid}
DTSTAMP:{dtstamp}
DTSTART:{format_datetime(start_dt)}
DTEND:{format_datetime(end_dt)}
SUMMARY:{escape_ical(summary)}
LOCATION:{escape_ical(location)}
DESCRIPTION:{escape_ical(description)}
{organizer}ATTENDEE;CN={ical_name(submission.nome_avvocato)};RSVP=TRUE:mailto:{submission.email}
STATUS:CONFIRMED
TRANSP:OPAQUE
PRIORITY:1
BEGIN:VALARM
TRIGGER:-P1D
ACTION:DISPLAY
DESCRIPTION:Promemoria: Udienza domani - R.G. {numero_rg}
END:VALARM
BEGIN:VALARM
TRIGGER:-PT2H
ACTION:DISPLAY
DESCRIPTION:Promemoria: Udienza tra 2 ore - R.G. {numero_rg}
END:VALARM
BEGIN:VALARM
TRIGGER:-PT2H
ACTION:EMAIL
SUMMARY:Promemoria: Udienza tra 2 ore - R.G. {numero_rg}
DESCRIPTION:L'udienza presso {escape_ical(tribunale_display)} inizierà tra 2 ore.
ATTENDEE:mailto:{submission.email}
END:VALARM
END:VEVENT
END:VCALENDAR"""
    
    return ical_content.strip()


def generate_domiciliazione_ical_filename(submission):
    """Genera il nome del file iCal per la domiciliazione."""
    date_str = submission.data_udienza.strftime('%Y%m%d')
    rg_clean = submission.numero_rg.replace('/', '-').replace(' ', '')
    return get_valid_filename(f"udienza-{submission.tribunale}-{rg_clean}-{date_str}.ics")
