"""
Servizio email per invio conferme prenotazione con allegato iCal.
"""
import logging
from django.core.mail import EmailMultiAlternatives
from django.conf import settings
from django.utils import timezone
from django.utils.html import escape, format_html, format_html_join
from django.utils.safestring import mark_safe
from sld_project.mail import contact_lines, get_studio, labelled, one_line, paragraph, signature, studio_inbox
from .ical import generate_ical, generate_ical_filename

logger = logging.getLogger(__name__)


# Traduzioni italiane per giorni e mesi
GIORNI_IT = {
    'Monday': 'Lunedì',
    'Tuesday': 'Martedì', 
    'Wednesday': 'Mercoledì',
    'Thursday': 'Giovedì',
    'Friday': 'Venerdì',
    'Saturday': 'Sabato',
    'Sunday': 'Domenica',
}

MESI_IT = {
    'January': 'Gennaio',
    'February': 'Febbraio',
    'March': 'Marzo',
    'April': 'Aprile',
    'May': 'Maggio',
    'June': 'Giugno',
    'July': 'Luglio',
    'August': 'Agosto',
    'September': 'Settembre',
    'October': 'Ottobre',
    'November': 'Novembre',
    'December': 'Dicembre',
}


def format_date_italian(date):
    """Formatta una data in italiano (es: Venerdì 23 Gennaio 2026)."""
    day_name = date.strftime('%A')
    month_name = date.strftime('%B')
    day_it = GIORNI_IT.get(day_name, day_name)
    month_it = MESI_IT.get(month_name, month_name)
    return f"{day_it} {date.day} {month_it} {date.year}"


def send_booking_confirmation(appointment):
    """
    Invia email di avviso al cliente e allo studio con allegato iCal.
    Ritorna un dict con lo stato di invio per ogni destinatario.
    """
    if appointment.status == 'lead':
        # L'email dice che la prenotazione è stata ricevuta e porta l'evento del calendario
        logger.warning(f"Email di avviso non inviata: la richiesta #{appointment.id} è ancora da ricontattare")
        return {'client': False, 'studio': False}
    
    # Genera il file iCal
    ical_content = generate_ical(appointment)
    ical_filename = generate_ical_filename(appointment)
    
    results = {'client': False, 'studio': False}
    
    # Email al cliente
    try:
        _send_client_email(appointment, ical_content, ical_filename)
        results['client'] = True
    except Exception as e:
        _log_failure("al cliente", appointment, e)
    
    # Email allo studio
    try:
        _send_studio_email(appointment, ical_content, ical_filename)
        results['studio'] = True
    except Exception as e:
        _log_failure("allo studio", appointment, e)
    
    logger.info(f"Email di avviso per appuntamento #{appointment.id}: {results}")
    
    return results


def _log_failure(name, appointment, error):
    # Solo il tipo: gli errori SMTP riportano gli indirizzi
    logger.error(f"Email {name} non inviata per appuntamento #{appointment.id}: {type(error).__name__}")


def _send_client_email(appointment, ical_content, ical_filename):
    """Invia email di avviso al cliente."""
    subject = f"Avviso prenotazione - Studio Legale"
    
    # Formatta la data in italiano
    data_italiana = format_date_italian(appointment.date)
    
    # Orari e durata dinamici
    ora_inizio = appointment.time.strftime('%H:%M')
    ora_fine = appointment.end_time.strftime('%H:%M')
    durata = appointment.duration_minutes
    importo = appointment.total_price_display
    
    studio = get_studio()
    if appointment.consultation_type == 'video':
        modalita = "Videochiamata"
        dove = f"""LINK PER LA VIDEOCHIAMATA:
{appointment.jitsi_url}

Collegati qualche minuto prima dell'orario previsto.

"""
    else:
        modalita = "In presenza"
        luogo = [studio['address'], labelled('Mappa', studio['maps_url'])]
        if any(luogo):
            luogo.insert(0, ' - '.join(filter(None, ['Studio Legale', studio['lawyer_name']])))
        dove = paragraph('DOVE TROVARCI:', *luogo)
    
    # Corpo email testuale
    text_content = f"""Gentile {appointment.first_name} {appointment.last_name},

La tua prenotazione è stata ricevuta!

DETTAGLI APPUNTAMENTO:
- Data: {data_italiana}
- Orario: {ora_inizio} - {ora_fine} ({durata} minuti)
- Modalità: {modalita}
- Importo: €{importo}

{dove}{paragraph('Per qualsiasi informazione:', *contact_lines(studio))}Trovi in allegato il file calendario (.ics) da aggiungere al tuo calendario.
Riceverai un promemoria automatico 1 ora prima dell'appuntamento.

Cordiali saluti,

{signature(studio)}
"""
    
    # Aggiungi dati fatturazione se presenti
    if appointment.has_invoice_data:
        invoice_section = f"""
---
DATI DI FATTURAZIONE FORNITI:
Intestatario: {appointment.invoice_name or '-'}
Indirizzo: {appointment.invoice_address or '-'}
CAP: {appointment.invoice_zip or '-'}, Città: {appointment.invoice_city or '-'}, Prov: {appointment.invoice_province or '-'}
Nazione: {appointment.invoice_country or 'Italia'}
P.IVA/CF: {appointment.invoice_vat or '-'}
SDI: {appointment.invoice_sdi or '-'}
PEC: {appointment.invoice_pec or '-'}
"""
        # Inserisci prima della firma
        text_content = text_content.replace("Cordiali saluti,", f"{invoice_section}\nCordiali saluti,")
    
    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[appointment.email],
        reply_to=studio['reply_to'],
    )
    
    # Allega il file iCal
    email.attach(ical_filename, ical_content, 'text/calendar')
    
    email.send()


def _send_studio_email(appointment, ical_content, ical_filename):
    """Invia email di notifica allo studio."""
    ora_inizio = appointment.time.strftime('%H:%M')
    ora_fine = appointment.end_time.strftime('%H:%M')
    
    cliente = one_line(f"{appointment.first_name} {appointment.last_name}")
    subject = f"Nuova prenotazione: {cliente} - {appointment.date.strftime('%d/%m/%Y')} ore {ora_inizio}-{ora_fine}"
    
    consultation_type = "Videochiamata" if appointment.consultation_type == 'video' else "In presenza"
    data_italiana = format_date_italian(appointment.date)
    durata = appointment.duration_minutes
    importo = appointment.total_price_display
    
    text_content = f"""NUOVA PRENOTAZIONE RICEVUTA

CLIENTE:
- Nome: {appointment.first_name} {appointment.last_name}
- Email: {appointment.email}
- Telefono: {appointment.phone}

APPUNTAMENTO:
- Data: {data_italiana}
- Orario: {ora_inizio} - {ora_fine} ({durata} minuti)
- Modalità: {consultation_type}
- Importo: €{importo}
"""
    
    if appointment.consultation_type == 'video':
        text_content += f"""
LINK VIDEOCHIAMATA:
{appointment.jitsi_url}
"""
    
    if appointment.notes:
        text_content += f"""
NOTE DEL CLIENTE:
{appointment.notes}
"""
    
    # Aggiungi dati fatturazione se presenti
    if appointment.has_invoice_data:
        text_content += f"""
═══════════════════════════════════════════════════════════
DATI DI FATTURAZIONE
═══════════════════════════════════════════════════════════
Intestatario: {appointment.invoice_name or '-'}
Indirizzo: {appointment.invoice_address or '-'}
CAP: {appointment.invoice_zip or '-'}, Città: {appointment.invoice_city or '-'}, Prov: {appointment.invoice_province or '-'}
Nazione: {appointment.invoice_country or 'Italia'}
P.IVA/CF: {appointment.invoice_vat or '-'}
SDI: {appointment.invoice_sdi or '-'}
PEC: {appointment.invoice_pec or '-'}
"""
    
    text_content += """
---
Il file calendario (.ics) è allegato a questa email.
"""
    
    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[studio_inbox('bookings_email')],
        reply_to=[appointment.email],  # Per rispondere direttamente al cliente
    )
    
    # Allega il file iCal
    email.attach(ical_filename, ical_content, 'text/calendar')
    
    email.send()


def send_payment_link_email(appointment, payment_url):
    """
    Invia email al cliente con il link per completare il pagamento.
    
    Args:
        appointment: Istanza Appointment
        payment_url: URL completo per il pagamento
    
    Returns:
        bool: True se l'email è stata inviata
    """
    studio = get_studio()
    data_italiana = format_date_italian(appointment.date)
    ora_inizio = appointment.time.strftime('%H:%M')
    ora_fine = appointment.end_time.strftime('%H:%M')
    importo = appointment.total_price_display
    scadenza = timezone.localtime(appointment.payment_link_expiry)
    
    metodo_display = "Carta di credito" if appointment.payment_method == 'stripe' else "PayPal"
    
    subject = f"Completa il pagamento - Appuntamento {data_italiana}"
    
    text_content = f"""Gentile {appointment.first_name},

Ti inviamo il link per completare il pagamento del tuo appuntamento.

RIEPILOGO APPUNTAMENTO:
- Data: {data_italiana}
- Orario: {ora_inizio} - {ora_fine}
- Importo: €{importo}
- Metodo di pagamento: {metodo_display}

Per completare il pagamento, clicca sul seguente link:
{payment_url}

Il link scade {format_date_italian(scadenza)} alle {scadenza.strftime('%H:%M')}. Dopo, chiedici di inviartene uno nuovo.

Se hai bisogno di assistenza o desideri modificare il metodo di pagamento, 
contattaci rispondendo a questa email.

Cordiali saluti,

{signature(studio)}
"""
    
    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[appointment.email],
        reply_to=studio['reply_to'],
    )
    
    try:
        result = email.send()
        logger.info(f"Email link pagamento inviata per appuntamento #{appointment.id} (result={result})")
        return bool(result)
    except Exception as e:
        _log_failure("con il link di pagamento", appointment, e)
        return False


def send_refund_notification(appointment, refund_id):
    """
    Invia email al cliente per confermare l'avvenuto rimborso.
    
    Args:
        appointment: Istanza Appointment
        refund_id: ID del rimborso effettuato
    
    Returns:
        bool: True se l'email è stata inviata
    """
    studio = get_studio()
    data_italiana = format_date_italian(appointment.date)
    ora_inizio = appointment.time.strftime('%H:%M')
    importo = appointment.amount_paid
    
    metodo_display = "Carta di credito (Stripe)" if appointment.payment_method == 'stripe' else "PayPal"
    
    subject = f"Conferma rimborso - Appuntamento del {data_italiana}"
    
    text_content = f"""Gentile {appointment.first_name},

Ti confermiamo che il rimborso relativo al tuo appuntamento è stato effettuato con successo.

DETTAGLI RIMBORSO:
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
📅 Appuntamento:     {data_italiana} ore {ora_inizio}
💰 Importo rimborsato: €{importo:.2f}
💳 Metodo:           {metodo_display}
🔖 ID Rimborso:      {refund_id}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

TEMPISTICHE:
Il rimborso verrà accreditato sul tuo metodo di pagamento originale entro:
- Carte di credito/debito: 5-10 giorni lavorativi
- PayPal: 3-5 giorni lavorativi

Se dopo questo periodo non hai ricevuto il rimborso, ti preghiamo di:
1. Verificare l'estratto conto del metodo di pagamento utilizzato
2. Contattare la tua banca o PayPal con l'ID rimborso sopra indicato
3. Contattarci per ulteriore assistenza

Ci scusiamo per eventuali disagi e ti ringraziamo per la comprensione.

Cordiali saluti,

{signature(studio)}
"""
    
    footer = format_html_join(mark_safe('<br>\n'), '{}', ((line,) for line in (
        format_html('<strong>{}</strong>', studio['signed_by']),
        studio['address'],
        studio['email'] and f"📧 {studio['email']}",
        studio['phone'] and f"📞 {studio['phone']}",
    ) if line))
    
    html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; line-height: 1.6; color: #1f2937; margin: 0; padding: 0; background-color: #f3f4f6;">
    <div style="max-width: 600px; margin: 0 auto; padding: 40px 20px;">
        <div style="background-color: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.1);">
            
            <!-- Header con icona rimborso -->
            <div style="background: linear-gradient(135deg, #059669 0%, #10b981 100%); padding: 32px; text-align: center;">
                <div style="font-size: 48px; margin-bottom: 12px;">✅</div>
                <h1 style="color: #ffffff; margin: 0; font-size: 24px; font-weight: 700; letter-spacing: -0.5px;">
                    Rimborso Confermato
                </h1>
            </div>
            
            <!-- Corpo email -->
            <div style="padding: 32px;">
                <p style="margin: 0 0 24px 0; color: #374151;">
                    Gentile <strong>{escape(appointment.first_name)}</strong>,
                </p>
                <p style="margin: 0 0 24px 0; color: #374151;">
                    Ti confermiamo che il rimborso relativo al tuo appuntamento è stato effettuato con successo.
                </p>
                
                <!-- Box dettagli rimborso -->
                <div style="background-color: #ecfdf5; border-radius: 8px; padding: 24px; margin: 24px 0;">
                    <h3 style="margin: 0 0 16px 0; font-size: 14px; text-transform: uppercase; letter-spacing: 1px; color: #059669;">
                        Dettagli Rimborso
                    </h3>
                    <table style="width: 100%; border-collapse: collapse;">
                        <tr>
                            <td style="padding: 8px 0; color: #6b7280;">📅 Appuntamento:</td>
                            <td style="padding: 8px 0; text-align: right; font-weight: 600;">{data_italiana} ore {ora_inizio}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 0; color: #6b7280;">💰 Importo rimborsato:</td>
                            <td style="padding: 8px 0; text-align: right; font-weight: 600; color: #059669; font-size: 18px;">€{importo:.2f}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 0; color: #6b7280;">💳 Metodo:</td>
                            <td style="padding: 8px 0; text-align: right; font-weight: 600;">{metodo_display}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px 0; color: #6b7280;">🔖 ID Rimborso:</td>
                            <td style="padding: 8px 0; text-align: right; font-family: monospace; font-size: 12px; color: #6b7280;">{escape(refund_id)}</td>
                        </tr>
                    </table>
                </div>
                
                <!-- Info tempistiche -->
                <div style="background-color: #fef3c7; border-left: 4px solid #f59e0b; padding: 16px; margin: 24px 0; border-radius: 0 8px 8px 0;">
                    <h4 style="margin: 0 0 8px 0; color: #92400e;">⏱️ Tempistiche accredito</h4>
                    <ul style="margin: 0; padding-left: 20px; color: #78350f;">
                        <li>Carte di credito/debito: 5-10 giorni lavorativi</li>
                        <li>PayPal: 3-5 giorni lavorativi</li>
                    </ul>
                </div>
                
                <p style="margin: 24px 0 0 0; color: #6b7280; font-size: 14px;">
                    Ci scusiamo per eventuali disagi e ti ringraziamo per la comprensione.
                </p>
            </div>
            
            <!-- Footer -->
            <div style="background-color: #f9fafb; padding: 24px 32px; border-top: 1px solid #e5e7eb;">
                <p style="margin: 0; font-size: 14px; color: #6b7280;">
                    {footer}
                </p>
            </div>
        </div>
    </div>
</body>
</html>
"""
    
    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[appointment.email],
        reply_to=studio['reply_to'],
    )
    email.attach_alternative(html_content, "text/html")
    
    try:
        result = email.send()
        logger.info(f"Email rimborso inviata per appuntamento #{appointment.id} (result={result})")
        return bool(result)
    except Exception as e:
        _log_failure("di rimborso", appointment, e)
        return False


def send_payment_alert(appointment, booking_number, payment_id, amount, reason):
    """
    Avvisa lo studio di un pagamento che il sito non può chiudere da solo.
    
    Args:
        appointment: Istanza Appointment, o None se non è più nel database
        booking_number: Numero di prenotazione
        payment_id: Ordine PayPal o pagamento Stripe da cercare sul conto
        amount: Importo incassato già formattato (es: 60,00 EUR), None se non noto
        reason: Motivo in italiano semplice
    
    Returns:
        bool: True se l'email è stata inviata. Gli errori li gestisce il chiamante.
    """
    text_content = f"""PAGAMENTO DA VERIFICARE A MANO

Motivo: {reason}.

PAGAMENTO:
- Prenotazione: n. {booking_number}
- Codice del pagamento: {payment_id}
- Importo: {amount or 'non noto'}
"""
    
    if appointment:
        text_content += f"""
CLIENTE:
- Nome: {appointment.first_name} {appointment.last_name}
- Email: {appointment.email}
- Telefono: {appointment.phone}

APPUNTAMENTO:
- Data: {format_date_italian(appointment.date)}
- Orario: {appointment.time.strftime('%H:%M')} - {appointment.end_time.strftime('%H:%M')}
"""
    
    text_content += """
COSA FARE:
Cerca il pagamento sul conto PayPal o Stripe con il codice qui sopra. Se il
denaro è arrivato, conferma la prenotazione scrivendo l'importo pagato, oppure
annullala e rimborsala, dall'area di amministrazione del sito. Una prenotazione in attesa scade dopo
30 minuti: se non la trovi più, accordati direttamente con il cliente.
"""
    
    email = EmailMultiAlternatives(
        subject=f"Pagamento da verificare: prenotazione n. {booking_number}",
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[studio_inbox('bookings_email')],
        reply_to=[appointment.email] if appointment else None,
    )
    
    result = email.send()
    logger.info(f"Avviso allo studio inviato per la prenotazione {booking_number} (result={result})")
    return bool(result)


def send_lead_alert(appointment, reason, updated=False, last=False):
    """
    Avvisa lo studio di una richiesta da ricontattare: il cliente non ha potuto pagare.
    
    Args:
        appointment: Istanza Appointment nello stato 'lead'
        reason: Perché il pagamento non è partito, in italiano semplice
        updated: Il cliente ha mandato di nuovo la richiesta, con altri dati
        last: I prossimi avvisi aspetteranno, perché le richieste sono troppe
    
    Returns:
        bool: True se l'email è stata inviata. Gli errori li gestisce il chiamante.
    """
    day = format_date_italian(appointment.date)
    start = appointment.time.strftime('%H:%M')
    subject = f"Richiesta da ricontattare: {day} ore {start}"
    news = ''
    if updated:
        subject = f"Richiesta aggiornata: {day} ore {start}"
        news = '''
ATTENZIONE: la stessa richiesta è arrivata di nuovo con altri dati, che trovi in
fondo alle note. I dati qui sotto sono quelli della prima.
'''
    if last:
        news += '''
ATTENZIONE: stanno arrivando molte richieste. Le prossime si salvano nel sito, ma i
loro avvisi arriveranno più tardi: controlla l'elenco Prenotazioni > Appuntamenti.
'''
    invoice = ''
    if appointment.has_invoice_data:
        lines = '\n'.join(f'- {label}: {value}' for label, value in appointment.invoice_details)
        invoice = f'\nDATI PER LA FATTURA:\n{lines}\n'
    text_content = f"""RICHIESTA DA RICONTATTARE
{news}
Un cliente ha chiesto una consulenza dal sito, ma il pagamento online non è partito.
Non ha pagato nulla, l'appuntamento non è confermato e l'orario è ancora libero.

Motivo: {reason}.

CLIENTE:
- Nome: {appointment.first_name} {appointment.last_name}
- Email: {appointment.email}
- Telefono: {appointment.phone}

RICHIESTA N. {appointment.pk}:
- Data: {day}
- Orario: {start} - {appointment.end_time.strftime('%H:%M')}
- Tipo: {appointment.get_consultation_type_display()}
- Importo: €{appointment.total_price_display}
- Allegati: {appointment.attachments.count()}

NOTE DEL CLIENTE:
{appointment.notes or 'Nessuna'}
{invoice}
COSA FARE:
Il cliente sa che lo studio lo ricontatterà. Dopo averlo sentito apri la richiesta
nell'area di amministrazione del sito, Prenotazioni > Appuntamenti, stato "Da
ricontattare": puoi confermarla o annullarla. Il link di pagamento serve solo quando
il pagamento online funziona.
"""
    
    email = EmailMultiAlternatives(
        subject=subject,
        body=text_content,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[studio_inbox('bookings_email')],
        reply_to=[appointment.email],
    )
    
    result = email.send()
    logger.info(f"Avviso allo studio inviato per la richiesta {appointment.pk} (result={result})")
    return bool(result)
