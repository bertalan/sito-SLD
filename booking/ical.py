"""
Generatore file iCal per appuntamenti.
"""
from datetime import datetime, timedelta
import hashlib

from django.utils import timezone

from sld_project.mail import (
    contact_lines, escape_ical, get_studio, ical_name, invitation_lines, labelled, paragraph,
)


def generate_ical(appointment):
    """
    Genera un file iCal (.ics) per l'appuntamento.
    Include reminder 1h prima e tutti i dettagli necessari.
    """
    studio = get_studio()
    studio_name = escape_ical(studio['studio_name'])
    
    # Combina data e ora, usa la durata dinamica dell'appuntamento
    start_dt = datetime.combine(appointment.date, appointment.time)
    end_dt = start_dt + timedelta(minutes=appointment.duration_minutes)
    
    # Formatta per iCal (formato: YYYYMMDDTHHMMSS)
    def format_datetime(dt):
        return dt.strftime('%Y%m%dT%H%M%S')
    
    # UID univoco per l'evento
    uid = hashlib.sha256(f"{appointment.id}-{appointment.date}-{appointment.time}".encode()).hexdigest()[:32]
    uid, method, organizer = invitation_lines(studio, uid)
    
    # Location e descrizione basate sul tipo di consulenza
    if appointment.consultation_type == 'video':
        location = f"Videochiamata Jitsi: {appointment.jitsi_url}"
        description = f"""Consulenza legale in videochiamata con {studio['signed_by']}.

Link per la videochiamata:
{appointment.jitsi_url}

Clicca sul link qualche minuto prima dell'orario previsto.

"""
    else:
        location = ' - '.join(filter(None, [studio['studio_name'], studio['address']]))
        description = f"Consulenza legale in presenza con {studio['signed_by']}.\n\n"
        description += paragraph(
            'Dove trovarci:', studio['address'], labelled('Mappa', studio['maps_url']))

    description += paragraph('Per informazioni:', *contact_lines(studio))
    description += paragraph('Note del cliente:', appointment.notes)

    # Timestamp creazione
    dtstamp = timezone.now().strftime('%Y%m%dT%H%M%SZ')
    
    ical_content = f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//{studio_name}//Prenotazioni//IT
CALSCALE:GREGORIAN
{method}BEGIN:VEVENT
{uid}
DTSTAMP:{dtstamp}
DTSTART:{format_datetime(start_dt)}
DTEND:{format_datetime(end_dt)}
SUMMARY:Consulenza legale - {studio_name}
LOCATION:{escape_ical(location)}
DESCRIPTION:{escape_ical(description.strip())}
{organizer}ATTENDEE;CN={ical_name(f'{appointment.first_name} {appointment.last_name}')};RSVP=TRUE:mailto:{appointment.email}
STATUS:CONFIRMED
TRANSP:OPAQUE
BEGIN:VALARM
TRIGGER:-PT1H
ACTION:DISPLAY
DESCRIPTION:Promemoria: Consulenza legale tra 1 ora
END:VALARM
BEGIN:VALARM
TRIGGER:-PT1H
ACTION:EMAIL
SUMMARY:Promemoria: Consulenza legale tra 1 ora
DESCRIPTION:La tua consulenza con {studio_name} inizierà tra 1 ora.
ATTENDEE:mailto:{appointment.email}
END:VALARM
END:VEVENT
END:VCALENDAR"""
    
    return ical_content.strip()


def generate_ical_filename(appointment):
    """Genera il nome del file iCal."""
    date_str = appointment.date.strftime('%Y%m%d')
    time_str = appointment.time.strftime('%H%M')
    return f"appuntamento-studio-legale-{date_str}-{time_str}.ics"
