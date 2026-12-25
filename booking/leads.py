"""
Richieste rimaste senza pagamento perché quello online non è partito.

Restano nel sito come lead, stato "Da ricontattare": non occupano lo slot, non
scadono e non risultano mai pagate. Lo studio ricontatta il cliente.
"""
import logging

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from . import email_service
from .models import INVOICE_FIELDS, Appointment, AppointmentAttachment
from .payment_service import RETRIED_ALERTS, retry_payment_alerts

logger = logging.getLogger(__name__)

# Dati di una richiesta ripetuta che lo studio deve sapere se sono diversi dai primi
COMPARED_FIELDS = ('first_name', 'last_name', 'phone', 'consultation_type', 'slot_count') + INVOICE_FIELDS

# Avvisi in un'ora, contati da ogni processo gunicorn: la cache è in memoria. Oltre, le
# richieste si salvano lo stesso e i loro avvisi partono nelle ore dopo, come quelli falliti.
ALERTS_PER_HOUR = 10


def save_as_lead(appointment, reason):
    """
    Trasforma in lead una prenotazione appena creata, il cui pagamento non è partito.

    Se lo stesso cliente ha già chiesto lo stesso giorno e la stessa ora, la richiesta
    si aggiunge al suo lead. Lo studio lo sa solo se porta qualcosa di nuovo.

    Args:
        reason: Motivo in italiano semplice, per l'email allo studio
    """
    updated = False
    with transaction.atomic():
        # Solo se è ancora in attesa: intanto lo studio può averla confermata o cancellata
        appointment = Appointment.objects.select_for_update().get(
            pk=appointment.pk, status='pending', amount_paid=0)
        lead = Appointment.objects.select_for_update().filter(
            status='lead', amount_paid=0, email__iexact=appointment.email,
            date=appointment.date, time=appointment.time).first()
        if lead:
            updated = _merge(lead, appointment)
        else:
            lead = appointment
            lead.status = 'lead'
            lead.save(update_fields=['status', 'updated_at'])

    if lead.studio_notified_at and not updated:
        return
    # Con una posta che non funziona è inutile insistere con le richieste precedenti
    if _alert_studio(lead, reason, updated):
        missed = Appointment.objects.filter(
            status='lead', amount_paid=0, studio_notified_at=None).order_by('pk')
        for other in missed[:RETRIED_ALERTS]:
            _alert_studio(other, 'il pagamento online non era disponibile')
        retry_payment_alerts()


def _merge(lead, repeated):
    """
    Aggiunge al lead una richiesta ripetuta, che poi si cancella. True se porta novità.

    I dati del lead non cambiano: chi conosce email, giorno e ora di un cliente può
    inviare il modulo al suo posto. Quelli diversi finiscono nelle note.
    """
    news = []
    for name in COMPARED_FIELDS:
        value = getattr(repeated, name)
        if not value or value == getattr(lead, name):
            continue
        display = getattr(repeated, f'get_{name}_display', lambda: value)()
        news.append(f'{lead._meta.get_field(name).verbose_name}: {display}')
        if not getattr(lead, name):
            setattr(lead, name, value)

    added = _move_attachments(repeated, lead)
    if added:
        news.append(f"Allegati: {', '.join(added)}")
    if repeated.notes not in lead.notes:
        news.append(f'Note: {repeated.notes}')

    if news:
        received = timezone.localtime().strftime('%d/%m/%Y alle %H:%M')
        lead.notes = '\n'.join([f'{lead.notes}\n', f'--- Nuova richiesta del {received} ---', *news])
        lead.save()
    repeated.delete()
    return bool(news)


def _move_attachments(source, lead):
    """Sposta nel lead gli allegati che non ha già. Restituisce i loro nomi."""
    added = []
    existing = list(AppointmentAttachment.objects.filter(appointment=lead))
    for attachment in AppointmentAttachment.objects.filter(appointment=source):
        if any(_same_file(attachment, other) for other in existing):
            continue
        attachment.appointment = lead
        attachment.save(update_fields=['appointment'])
        added.append(attachment.original_filename)
    return added


def _same_file(one, other):
    if one.original_filename != other.original_filename:
        return False
    try:
        with one.file.open('rb') as a, other.file.open('rb') as b:
            return a.read() == b.read()
    except OSError:  # se uno dei due non si legge, meglio un allegato in più
        return False


def _alert_studio(lead, reason, updated=False):
    """Avvisa lo studio. Il lead è già salvato: un errore qui va solo nei log."""
    key = f'lead-alerts-{timezone.now():%Y%m%d%H}'
    count = cache.get(key, 0)
    sent = False
    if count >= ALERTS_PER_HOUR:
        logger.warning(f"Lead {lead.pk} salvato, avviso rimandato: troppe richieste in quest'ora")
    else:
        try:
            sent = email_service.send_lead_alert(lead, reason, updated, last=count + 1 == ALERTS_PER_HOUR)
        except Exception as e:
            # Solo il tipo: gli errori SMTP riportano gli indirizzi
            logger.error(f"Avviso allo studio non inviato per il lead {lead.pk}: {type(e).__name__}")
    if sent:
        cache.set(key, count + 1, 60 * 60)
    # Un aggiornamento non arrivato si ritenta come un primo avviso
    lead.studio_notified_at = timezone.now() if sent else None
    Appointment.objects.filter(pk=lead.pk).update(studio_notified_at=lead.studio_notified_at)
    return sent
