from django.shortcuts import render, redirect
from django.views import View
from django.views.generic import TemplateView
from django.http import JsonResponse
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from datetime import datetime, date, timedelta
from decimal import Decimal
import json
import logging
import re

from .google_calendar import sync_google_calendar_events
from .leads import save_as_lead
from .models import Appointment, AvailabilityRule, BlockedDate, AppointmentAttachment
from .payment_config import payment_config
from .payment_service import (
    PaymentResult, appointment_from_success_token, is_simulated, payment_service, record_payment,
    record_stripe_session, success_url,
)
from sld_project.models import SiteSettings
from sld_project.validators import validate_attachment_file
from sld_project.ratelimit import RateLimitMixin, RATE_LIMITS

logger = logging.getLogger(__name__)

# Dati di fatturazione di cui il modello controlla solo la lunghezza: forma e spiegazione per il cliente
INVOICE_FORMATS = {
    'invoice_province': (r'[A-Z]{2}', 'Scrivi la sigla di due lettere, ad esempio LE, oppure lascia vuoto.'),
    'invoice_sdi': (r'[A-Z0-9]{6,7}', 'Servono 7 lettere o numeri (6 per gli enti pubblici), oppure lascia vuoto.'),
}


class BookingView(TemplateView):
    template_name = 'booking/booking.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Il prezzo da Impostazioni Studio, le durate dal .env
        price_cents = SiteSettings.get_current().booking_price_cents
        context['booking_price_cents'] = price_cents
        context['booking_price'] = f"{price_cents / 100:.2f}".replace('.', ',')
        context['slot_duration'] = settings.BOOKING_SLOT_DURATION
        context['max_slots'] = settings.BOOKING_MAX_SLOTS
        
        # Modalità pagamento per il frontend
        context['is_demo_mode'] = payment_service.is_demo
        
        today = date.today()
        available_dates = []
        
        # NOTA: Google Calendar sync ora avviene in background via middleware
        # Non più necessario il sync sincrono qui che rallentava il caricamento
        
        for i in range(1, 61):  # 60 giorni di disponibilità
            check_date = today + timedelta(days=i)
            if Appointment.get_available_slots(check_date):
                available_dates.append(check_date.isoformat())
        
        context['available_dates'] = json.dumps(available_dates)
        return context


def get_available_slots(request, date):
    """API per ottenere gli slot disponibili per una data."""
    try:
        target_date = datetime.strptime(date, '%Y-%m-%d').date()
        slots = Appointment.get_available_slots(target_date)
        return JsonResponse({
            'slots': [slot.strftime('%H:%M') for slot in slots]
        })
    except ValueError:
        return JsonResponse({'error': 'Data non valida'}, status=400)


def prefetch_calendar(request):
    """
    Endpoint per verificare lo stato della sincronizzazione Google Calendar.
    Il middleware ora gestisce il sync in background, questo endpoint
    serve principalmente per debug o refresh manuale.
    """
    from django.core.cache import cache
    
    # Verifica se è stata fatta una sincronizzazione recente
    last_sync = cache.get('google_calendar_last_sync')
    sync_in_progress = cache.get('google_calendar_sync_in_progress')
    
    return JsonResponse({
        'last_sync': last_sync.isoformat() if last_sync else None,
        'sync_active': bool(sync_in_progress),
        'message': 'Sync gestito da middleware in background'
    })


class CreateCheckoutSession(RateLimitMixin, View):
    """Creates a payment checkout session for booking appointments."""
    MAX_UPLOAD_SIZE = 20 * 1024 * 1024  # 20MB
    rate_limit = RATE_LIMITS['booking']  # Rate limit: 10/minute per IP
    
    def post(self, request):
        try:
            # Supporta sia JSON che FormData
            if request.content_type and 'multipart/form-data' in request.content_type:
                data = request.POST.dict()
                files = request.FILES.getlist('attachments')
                
                # Verifica dimensione totale file
                total_size = sum(f.size for f in files)
                if total_size > self.MAX_UPLOAD_SIZE:
                    return _refused('La dimensione totale degli allegati supera i 20MB', 'attachments')
                
                # Valida tipo e contenuto di ogni file
                for f in files:
                    try:
                        validate_attachment_file(f)
                    except ValidationError as e:
                        return _refused(f'File "{f.name}": {e.message}', 'attachments')
            else:
                data = json.loads(request.body)
                files = []
            
            payment_method = data.get('payment_method', payment_config.default_method)
            if not payment_config.any_payment_enabled:
                payment_method = payment_config.default_method
            elif payment_method not in payment_config.enabled_methods:
                return JsonResponse({
                    'error': 'Il metodo di pagamento scelto non è disponibile. Ricarica la pagina e scegline un altro.'
                }, status=400)
            consultation_type = data.get('consultation_type', 'in_person')
            slot_count = int(data.get('slot_count', 1))
            
            # Valida slot_count
            max_slots = settings.BOOKING_MAX_SLOTS
            if slot_count < 1 or slot_count > max_slots:
                return JsonResponse({'error': f'Il numero di slot deve essere tra 1 e {max_slots}'}, status=400)
            
            target_date = datetime.strptime(data['date'], '%Y-%m-%d').date()
            target_time = datetime.strptime(data['time'], '%H:%M').time()
            
            # Calcola tutti gli slot necessari
            slot_duration = settings.BOOKING_SLOT_DURATION
            required_slots = []
            current_dt = datetime.combine(target_date, target_time)
            for i in range(slot_count):
                required_slots.append(current_dt.time())
                current_dt += timedelta(minutes=slot_duration)
            
            # Prima della transazione: può scaricare il calendario da Google
            sync_google_calendar_events()
            
            with transaction.atomic():
                Appointment.lock_slots(target_date)
                
                Appointment.delete_abandoned()
                
                # Verifica che tutti gli slot consecutivi siano disponibili
                available_slots = Appointment.get_available_slots(target_date)
                for slot in required_slots:
                    if slot not in available_slots:
                        return _refused(
                            f'Lo slot delle {slot.strftime("%H:%M")} non è disponibile. Seleziona un altro orario.', 'time')
                
                # Crea l'appuntamento in stato pending
                appointment = Appointment(
                    first_name=data['first_name'],
                    last_name=data['last_name'],
                    email=data['email'],
                    phone=data['phone'],
                    notes=data.get('notes', ''),
                    consultation_type=consultation_type,
                    date=target_date,
                    time=target_time,
                    slot_count=slot_count,
                    status='pending',
                    payment_method=payment_method,
                    # Dati fatturazione (opzionali)
                    invoice_name=data.get('invoice_name', '').strip() or None,
                    invoice_address=data.get('invoice_address', '').strip() or None,
                    invoice_zip=data.get('invoice_zip', '').strip() or None,
                    invoice_city=data.get('invoice_city', '').strip() or None,
                    invoice_province=data.get('invoice_province', '').strip().upper() or None,
                    invoice_country=data.get('invoice_country', '').strip() or 'Italia',
                    invoice_vat=data.get('invoice_vat', '').strip().upper() or None,
                    invoice_sdi=data.get('invoice_sdi', '').strip().upper() or None,
                    invoice_pec=data.get('invoice_pec', '').strip().lower() or None,
                )
                try:
                    _check_invoice_formats(appointment)
                    appointment.clean_fields(exclude=['notes'])
                except ValidationError as e:
                    return _refused(*_first_error(e))
                appointment.save()
            
            # Genera il codice videochiamata se necessario (forza save per avere pk)
            if consultation_type == 'video':
                appointment.save()
            
        except IntegrityError:
            # L'admin non passa dalla fila di lock_slots: qui decide il vincolo del database
            return _refused("L'orario scelto è stato appena occupato. Seleziona un altro orario.", 'time')
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            logger.warning(f"Checkout: dati incompleti o non validi ({type(e).__name__})")
            return JsonResponse({
                'error': 'I dati della prenotazione sono incompleti o non validi. Ricarica la pagina e riprova.'
            }, status=400)
        except Exception as e:
            return _not_saved(e)
        
        try:
            # Salva gli allegati
            for f in files:
                AppointmentAttachment.objects.create(
                    appointment=appointment,
                    file=f,
                    original_filename=f.name
                )
            
            # Usa il servizio di pagamento unificato
            result = payment_service.create_payment(request, appointment, data)
            if result.success:
                return JsonResponse({'url': result.redirect_url})
            
            # Il pagamento non è partito: la richiesta resta e lo studio ricontatta il cliente
            save_as_lead(appointment, result.error)
            return JsonResponse({'url': reverse('booking:request_received')})
        except Exception as e:
            _discard(appointment)
            return _not_saved(e)


def _discard(appointment):
    """Cancella con i suoi file la prenotazione appena creata, se è ancora in attesa."""
    with transaction.atomic():
        for unpaid in Appointment.objects.select_for_update().filter(
                pk=appointment.pk, status='pending', amount_paid=0):
            unpaid.delete()


def _not_saved(error):
    # Solo il tipo: il testo di un errore del DB può contenere i dati del cliente
    logger.error(f"Checkout: richiesta non registrata: {type(error).__name__}")
    return JsonResponse({
        'error': 'Non siamo riusciti a registrare la richiesta e non ti è stato addebitato nulla. Riprova tra '
                 'qualche minuto oppure chiama lo studio: i recapiti sono nella pagina Contatti.'
    }, status=500)


def _check_invoice_formats(appointment):
    for name, (pattern, message) in INVOICE_FORMATS.items():
        value = getattr(appointment, name)
        if value and not re.fullmatch(pattern, value):
            raise ValidationError({name: message})


def _refused(message, field):
    """La pagina scrive il messaggio accanto al campo che ha questo nome."""
    return JsonResponse({'error': message, 'field': field}, status=400)


def _first_error(error):
    """Spiegazione e campo del primo errore di validazione."""
    name, messages = next(iter(error.message_dict.items()))
    return f'{Appointment._meta.get_field(name).verbose_name}: {messages[0]}', name


class RequestReceivedView(TemplateView):
    """Uguale per tutti: nessun dato della richiesta, né qui né nell'indirizzo."""
    template_name = 'booking/request_received.html'


@method_decorator(never_cache, name='dispatch')
class BookingSuccessView(TemplateView):
    """I dati della prenotazione compaiono solo con un token valido (success_url)."""
    template_name = 'booking/success.html'
    
    def get(self, request, *args, **kwargs):
        session_id = request.GET.get('session_id')
        result = self._confirm_stripe_payment(session_id) if session_id else None
        if result and result.problem:
            return _problem_page(request, result)
        return super().get(request, *args, **kwargs)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['is_demo_mode'] = payment_service.is_demo
        context['appointment'] = appointment_from_success_token(self.request.GET.get('token'))
        return context
    
    def _confirm_stripe_payment(self, session_id):
        """Conferma la prenotazione solo se per Stripe la sessione è pagata."""
        try:
            if payment_service.is_demo:
                if not is_simulated(session_id):  # un pagamento vero, iniziato prima di passare in demo
                    return None
                appointment = Appointment.objects.filter(stripe_payment_intent_id=session_id).first()
                if appointment is None:
                    return None
                return record_payment(
                    appointment.pk, appointment.total_price, session_id, method='stripe')
            
            if not payment_config.stripe_enabled:
                return None
            
            import stripe
            stripe.api_key = settings.STRIPE_SECRET_KEY
            return record_stripe_session(stripe.checkout.Session.retrieve(session_id))
        except Exception as e:
            logger.error(f"Stripe success error: {type(e).__name__}")
            return None


def _problem_page(request, result):
    """Pagina per quando non si può dire né "confermato" né "annullato"."""
    return render(request, 'booking/payment_problem.html', {
        'problem': result.problem,
        'appointment_id': result.appointment_id,
    })


class BookingCancelView(TemplateView):
    template_name = 'booking/cancel.html'


@csrf_exempt
@require_POST
def stripe_webhook(request):
    """
    Webhook Stripe per conferma pagamento.
    
    SICUREZZA:
    - Con Stripe spento, o senza un segreto vero, ogni richiesta viene rifiutata
    - La firma viene SEMPRE verificata tramite STRIPE_WEBHOOK_SECRET
    - In demo mode, il webhook è disabilitato (non ci sono pagamenti reali)
    - @csrf_exempt è corretto qui perché Stripe non può inviare token CSRF
    """
    if not payment_config.stripe_enabled:
        return JsonResponse({'error': 'Stripe non attivo'}, status=403)
    
    # In demo mode, non ci sono pagamenti reali, ignora il webhook
    # ma logga comunque per debugging
    if payment_service.is_demo:
        logger.info("Stripe webhook received in demo mode - ignoring")
        return JsonResponse({'status': 'demo_mode_ignored'})
    
    if not payment_config.stripe_webhook_secret_is_real:
        logger.error("Webhook Stripe rifiutato: STRIPE_WEBHOOK_SECRET è vuoto o un segnaposto")
        return JsonResponse({'error': 'Webhook non configurato'}, status=403)
    
    # VERIFICA FIRMA OBBLIGATORIA per tutti gli altri casi
    result = payment_service.verify_webhook(request, 'stripe')
    
    if not result.get('valid'):
        logger.warning(f"Invalid Stripe webhook: {result.get('error')}")
        return JsonResponse({'error': result.get('error', 'Invalid webhook')}, status=400)
    
    event = result.get('event')
    if event and event['type'] == 'checkout.session.completed':
        record_stripe_session(event['data']['object'])
    
    return JsonResponse({'status': 'success'})


def _appointment_for_paypal_order(appointment_id, order_id):
    """La prenotazione, solo se order_id è l'ordine PayPal creato per lei."""
    try:
        appointment = Appointment.objects.get(pk=appointment_id, payment_method='paypal')
    except (Appointment.DoesNotExist, ValueError):
        return None
    if order_id and constant_time_compare(order_id, appointment.paypal_payment_id):
        return appointment
    return None


@never_cache
def paypal_execute(request):
    """
    Ritorno del cliente da PayPal: incassa l'ordine e conferma la prenotazione.
    
    Se l'esito è incerto la pagina resta su questo URL: ricaricarla riprova.
    """
    # PayPal rimanda al sito con l'ID dell'ordine nel parametro 'token'
    appointment = _appointment_for_paypal_order(
        request.GET.get('appointment_id'), request.GET.get('token'))
    if appointment is None:
        result = PaymentResult(success=False, problem='unmatched')
    else:
        result = payment_service.execute_payment(request, appointment)
    
    if result.success:
        return redirect(success_url(appointment))
    if result.problem:
        return _problem_page(request, result)
    return redirect('/prenota/cancel/')


def _payment_unavailable(request):
    """Dal link non si può pagare adesso. La prenotazione resta com'è."""
    return render(request, 'booking/payment_link_error.html', {
        'title': 'PAGAMENTO NON DISPONIBILE',
        'error_message': 'In questo momento il pagamento online non è disponibile. Non ti è stato addebitato '
                         'nulla e la tua prenotazione resta in attesa: telefona o scrivi allo studio.',
    })


class PaymentLinkView(View):
    """
    View per il pagamento tramite link diretto.
    Usata quando lo studio invia il link di pagamento al cliente.
    """
    
    def _refusal(self, request, appointment, token):
        """La pagina che spiega perché da questo link non si può pagare, o None."""
        link = appointment.payment_link_state(token)
        if link == 'wrong':
            return render(request, 'booking/payment_link_error.html', status=403)
        if appointment.status == 'lead':
            return render(request, 'booking/payment_link_error.html')
        if not appointment.can_be_paid:
            return render(request, 'booking/payment_link_error.html', {
                'error_message': 'Questo appuntamento è già stato pagato o annullato.'
            })
        if link == 'expired':
            return render(request, 'booking/payment_link_error.html', {
                'title': 'LINK SCADUTO',
                'error_message': 'Il link di pagamento è scaduto e la prenotazione non è confermata. Telefona o '
                                 'scrivi allo studio, che può inviartene uno nuovo.',
            }, status=403)
        if not payment_config.any_payment_enabled:
            return _payment_unavailable(request)
        return None
    
    def get(self, request, appointment_id):
        """Mostra la pagina di pagamento con i dati dell'appuntamento."""
        from django.shortcuts import get_object_or_404
        
        token = request.GET.get('token')
        appointment = get_object_or_404(Appointment, id=appointment_id)
        refusal = self._refusal(request, appointment, token)
        if refusal:
            return refusal
        
        # Usa il prezzo calcolato dal modello (basato su slot_count e sul prezzo in Impostazioni Studio)
        amount_due = appointment.total_price
        
        context = {
            'appointment': appointment,
            'token': token,
            'amount_due': amount_due,
            'amount_due_display': appointment.total_price_display,
            'payment_method': (
                appointment.payment_method if appointment.payment_method in payment_config.enabled_methods
                else payment_config.default_method),
            'is_demo_mode': payment_service.is_demo,
        }
        
        return render(request, 'booking/payment_link.html', context)
    
    def post(self, request, appointment_id):
        """Processa il pagamento dal link."""
        from django.shortcuts import get_object_or_404
        from django.http import HttpResponseRedirect
        
        token = request.POST.get('token') or request.GET.get('token')
        appointment = get_object_or_404(Appointment, id=appointment_id)
        refusal = self._refusal(request, appointment, token)
        if refusal:
            return refusal
        
        # Aggiorna metodo di pagamento se cambiato
        method = request.POST.get('payment_method') or appointment.payment_method
        if method not in payment_config.enabled_methods:
            return _payment_unavailable(request)
        if method != appointment.payment_method:
            appointment.payment_method = method
            appointment.save(update_fields=['payment_method'])
        
        # Crea sessione di pagamento
        data = {
            'date': appointment.date.isoformat(),
            'time': appointment.time.strftime('%H:%M'),
        }
        
        result = payment_service.create_payment(request, appointment, data)
        
        if result.success:
            # Redirect diretto al gateway di pagamento
            return HttpResponseRedirect(result.redirect_url)
        
        # Intanto può essere stata pagata da un'altra scheda
        appointment = get_object_or_404(Appointment, id=appointment_id)
        return self._refusal(request, appointment, token) or _payment_unavailable(request)
