import logging
import time

from django.core.mail import EmailMultiAlternatives
from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import OFFICE_WITHOUT_HEARING, DomiciliazioniDocument, DomiciliazioniSubmission
from .ical import generate_domiciliazione_ical, generate_domiciliazione_ical_filename
from sld_project.mail import get_studio, one_line, signature, studio_inbox
from sld_project.private_files import remove_from_disk
from sld_project.validators import validate_document_file

logger = logging.getLogger(__name__)


# Traduzioni italiane per giorni e mesi
GIORNI_IT = {
    'Monday': 'Lunedì', 'Tuesday': 'Martedì', 'Wednesday': 'Mercoledì',
    'Thursday': 'Giovedì', 'Friday': 'Venerdì', 'Saturday': 'Sabato', 'Sunday': 'Domenica',
}
MESI_IT = {
    'January': 'Gennaio', 'February': 'Febbraio', 'March': 'Marzo', 'April': 'Aprile',
    'May': 'Maggio', 'June': 'Giugno', 'July': 'Luglio', 'August': 'Agosto',
    'September': 'Settembre', 'October': 'Ottobre', 'November': 'Novembre', 'December': 'Dicembre',
}

def format_date_italian(date):
    """Formatta una data in italiano (es: Venerdì 23 Gennaio 2026)."""
    day_it = GIORNI_IT.get(date.strftime('%A'), date.strftime('%A'))
    month_it = MESI_IT.get(date.strftime('%B'), date.strftime('%B'))
    return f"{day_it} {date.day} {month_it} {date.year}"


# ═══════════════════════════════════════════════════════════════════════════
# ANTI-BOT VALIDATION
# ═══════════════════════════════════════════════════════════════════════════

MIN_FORM_TIME_SECONDS = 10      # Tempo minimo per compilare il form
MAX_FORM_TIME_SECONDS = 7200    # 2 ore massimo (form non scade troppo presto)


def _check_anti_bot(request):
    """
    Validazione anti-bot a 3 livelli. Ritorna il motivo del blocco, vuoto se è tutto a posto.
    1. Honeypot: campo nascosto che deve restare vuoto
    2. Timestamp: il form deve essere stato compilato in un tempo ragionevole
    3. JS proof-of-work: token generato dal JavaScript lato client
    """
    data = request.POST

    # --- Livello 1: Honeypot ---
    if data.get('website_url', ''):
        return 'honeypot'

    # --- Livello 2: Timestamp ---
    try:
        elapsed = int(time.time()) - int(data.get('_form_ts', ''))
    except ValueError:
        return 'no_timestamp'
    if elapsed < MIN_FORM_TIME_SECONDS:
        return 'too_fast'
    if elapsed > MAX_FORM_TIME_SECONDS:
        return 'expired'

    # --- Livello 3: JS proof-of-work token ---
    if ':' not in data.get('_bot_check', ''):
        return 'no_js_token'

    return ''


# ═══════════════════════════════════════════════════════════════════════════
# INVIO DEL MODULO
# ═══════════════════════════════════════════════════════════════════════════

FORM_FIELDS = (
    'nome_avvocato', 'email', 'telefono', 'ordine_appartenenza', 'tribunale', 'tipo_udienza',
    'sezione', 'giudice', 'numero_rg', 'parti_causa', 'data_udienza', 'ora_udienza',
    'attivita_richieste', 'note',
)

# Avvisi non partiti che si ritentano a ogni richiesta: il collega intanto aspetta
RETRIED_ALERTS = 3


def process_domiciliazione_form(request, page):
    """
    Registra la richiesta e avvisa studio e cliente.

    Ritorna (submission, None) oppure, se la richiesta non è stata registrata,
    (None, problem): che cosa dire al cliente e i dati da rimettere nel modulo.
    """
    values = {name: request.POST.get(name, '') for name in FORM_FIELDS}
    fields = {name: value.strip() for name, value in values.items()}
    problem = {'values': values, 'has_files': bool(request.FILES)}

    blocked = _check_anti_bot(request)
    if blocked:
        # Al cliente si dice solo di riprovare: il controllo che lo ha fermato aiuterebbe i bot
        logger.warning(f"Domiciliazione bloccata: {blocked}")
        return None, {**problem, 'kind': 'blocked'}
    # Chi corregge un errore può inviare subito, senza sembrare un bot troppo veloce
    values['_form_ts'] = request.POST['_form_ts']

    try:
        submission = DomiciliazioniSubmission(page=page, **{
            **fields,
            'data_udienza': fields['data_udienza'] or None,
            'ora_udienza': fields['ora_udienza'] or None,
        })
        files = request.FILES.getlist('documents')
        errors = _field_errors(submission) + _file_errors(files)
        if errors:
            return None, {**problem, 'kind': 'refused', 'errors': errors}
        _save(submission, files)
    except Exception as e:
        # Solo il tipo: il testo di un errore del DB può contenere i dati del cliente
        logger.error(f"Domiciliazione non registrata: {type(e).__name__}")
        return None, {**problem, 'kind': 'unexpected'}

    # Con una posta che non funziona è inutile insistere con le richieste precedenti
    if _notify(submission):
        # Quelle già lavorate, o scritte dallo studio nel pannello (senza pagina), le conosce già
        missed = DomiciliazioniSubmission.objects.filter(
            studio_notified_at=None, status='pending', page__isnull=False).order_by('pk')
        for other in missed[:RETRIED_ALERTS]:
            _notify(other, retry=True)
    return submission, None


def _notify(submission, retry=False):
    """Spedisce le email di una richiesta già salvata. True se l'avviso allo studio è partito."""
    try:
        return send_domiciliazione_notification(submission, retry)['studio']
    except Exception as e:
        # La richiesta è salvata: dire il contrario al cliente gliela farebbe ripetere
        logger.error(f"Email non inviate per la domiciliazione n. {submission.pk}: {type(e).__name__}")
        return False


def _field_errors(submission):
    """I dati non validi: (campo, spiegazione). Le date lette diventano oggetti Python."""
    errors = {}
    if submission.tribunale not in ('', OFFICE_WITHOUT_HEARING):
        if not submission.numero_rg:
            errors['numero_rg'] = 'è obbligatorio. Se non c\'è ancora scrivi "da assegnare".'
        if not submission.data_udienza:
            errors['data_udienza'] = 'è obbligatoria.'
    try:
        submission.clean_fields(exclude=() if submission.numero_rg else ('numero_rg',))
    except ValidationError as e:
        errors.update({name: messages[0] for name, messages in e.message_dict.items()})
    return [(name, f'{submission._meta.get_field(name).verbose_name}: {error}')
            for name, error in errors.items()]


def _file_errors(files):
    """Come _field_errors, per i documenti che non si possono accettare."""
    errors = []
    for f in files:
        try:
            validate_document_file(f)
        except ValidationError as e:
            errors.append(('documents', f'File "{f.name}": {e.message}'))
    return errors


def _save(submission, files):
    """Salva la richiesta con tutti i documenti, oppure niente."""
    written = []
    try:
        with transaction.atomic():
            submission.save()
            for f in files:
                document = DomiciliazioniDocument(submission=submission, original_filename=f.name)
                document.file.save(f.name, f, save=False)
                written.append(document.file)
                document.save()
    except Exception:
        # Il database torna indietro da solo, i file no
        for file in written:
            remove_from_disk(file, "Documento di una domiciliazione non registrata")
        raise


def send_domiciliazione_notification(submission, retry=False):
    """
    Invia email di notifica per nuova richiesta domiciliazione con allegato iCal.

    Args:
        retry: Solo l'avviso allo studio non partito la prima volta, senza i documenti:
            se la posta li ha rifiutati perché troppo grandi, li rifiuterebbe ancora

    Returns:
        dict: {'client': bool, 'studio': bool}, True se l'email è stata inviata
    """
    sent = {'client': False, 'studio': False}
    studio = get_studio()
    
    tribunale_display = submission.get_tribunale_display()
    tipo_display = submission.get_tipo_udienza_display()
    
    ora_str = submission.ora_udienza.strftime('%H:%M') if submission.ora_udienza else 'Da definire'
    numero_rg = submission.numero_rg or 'non indicato'
    
    # Per l'UNEP la data può mancare: senza data niente evento per il calendario
    data_italiana = 'Da definire'
    attachments = []
    if submission.data_udienza:
        data_italiana = format_date_italian(submission.data_udienza)
        attachments.append((
            generate_domiciliazione_ical_filename(submission),
            generate_domiciliazione_ical(submission),
            'text/calendar',
        ))
    
    documents = submission.documents.count()
    if retry and documents:
        documents = f'{documents} (da scaricare dal pannello, nella richiesta)'
    
    # Email allo studio
    subject = f"Nuova richiesta domiciliazione - R.G. {numero_rg} - {tribunale_display}"
    
    body = f"""NUOVA RICHIESTA DOMICILIAZIONE

AVVOCATO RICHIEDENTE:
- Nome: {submission.nome_avvocato}
- Email: {submission.email}
- Telefono: {submission.telefono or 'Non indicato'}
- Ordine: {submission.ordine_appartenenza or 'Non indicato'}

ATTIVITÀ RICHIESTE:
- Tribunale/ufficio: {tribunale_display}
- Servizio: {tipo_display}
- Sezione: {submission.sezione or 'Non indicata'}
- Giudice: {submission.giudice or 'Non indicato'}

CAUSA:
- Numero R.G.: {numero_rg}
- Parti: {submission.parti_causa or 'Non indicate'}
- Data udienza: {data_italiana}
- Ora udienza: {ora_str}

ATTIVITÀ RICHIESTE:
{submission.attivita_richieste or 'Nessuna attità richiesta'}

NOTE:
{submission.note or 'Nessuna nota'}

---
Documenti allegati: {documents}
"""
    if attachments:
        body += "File calendario (.ics) allegato.\n"
    
    try:
        email = EmailMultiAlternatives(
            subject=one_line(subject),
            body=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[studio_inbox('domiciliazioni_email')],
            reply_to=[submission.email],
        )
        for attachment in attachments:
            email.attach(*attachment)
        # Allega i documenti caricati dall'utente
        for doc in () if retry else submission.documents.all():
            try:
                doc.file.open('rb')
                email.attach(one_line(doc.original_filename), doc.file.read(), None)
                doc.file.close()
            except Exception as doc_err:
                logger.error(f"Documento n. {doc.pk} non allegato all'email: {type(doc_err).__name__}")
        email.send()
        sent['studio'] = True
    except Exception as e:
        logger.error(f"Email allo studio non inviata per la domiciliazione n. {submission.pk}: {type(e).__name__}")
    if sent['studio']:
        submission.studio_notified_at = timezone.now()
        DomiciliazioniSubmission.objects.filter(pk=submission.pk).update(
            studio_notified_at=submission.studio_notified_at)
    if retry:
        return sent
    
    # Email di avviso all'avvocato
    confirm_subject = f"Avviso richiesta domiciliazione - R.G. {numero_rg}"
    calendar_note = """
In allegato si trova il file calendario (.ics) da aggiungere al proprio calendario.
Sarà inviato un promemoria automatico il giorno prima e 2 ore prima dell'udienza.
""" if attachments else ''
    confirm_body = f"""Gentile Collega {submission.nome_avvocato},

La tua richiesta di domiciliazione è stata ricevuta correttamente.

RIEPILOGO:
- Tribunale/Attività: {tribunale_display}
- Servizio: {tipo_display}
- R.G.: {numero_rg}
- Data udienza: {data_italiana}
- Ora: {ora_str}

Ti confermeremo la presa in carico al più presto.
{calendar_note}
Cordiali saluti,
-- 
{signature(studio)}
"""
    
    try:
        confirm_email = EmailMultiAlternatives(
            subject=one_line(confirm_subject),
            body=confirm_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[submission.email],
            reply_to=studio['reply_to'],
        )
        for attachment in attachments:
            confirm_email.attach(*attachment)
        confirm_email.send()
        sent['client'] = True
    except Exception as e:
        logger.error(f"Email al cliente non inviata per la domiciliazione n. {submission.pk}: {type(e).__name__}")
    return sent
