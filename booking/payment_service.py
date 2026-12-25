"""
Sistema di pagamento con tre modalità:
- demo: Simula il pagamento (sempre successo)
- sandbox: Usa i dati di test Stripe/PayPal
- live: Usa i dati reali di produzione
"""
import uuid
import logging
from abc import ABC, abstractmethod
from decimal import Decimal
from urllib.parse import urlencode

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from . import email_service
from .models import Appointment
from .payment_config import payment_config

logger = logging.getLogger(__name__)

PAID_STATUSES = ('confirmed', 'completed')

STUDIO_ALERT_INTERVAL = 24 * 60 * 60  # secondi

# Avvisi non partiti che si ritentano a ogni richiesta: il cliente intanto aspetta
RETRIED_ALERTS = 3

SUCCESS_TOKEN_SALT = 'booking.success'
SUCCESS_TOKEN_MAX_AGE = 60 * 60  # secondi: poi i dettagli restano nell'email


def success_url(appointment):
    """Pagina di successo con il token che permette di vedere i dati."""
    token = signing.dumps(appointment.pk, salt=SUCCESS_TOKEN_SALT)
    return f"{reverse('booking:success')}?{urlencode({'token': token})}"


def appointment_from_success_token(token):
    """Prenotazione confermata indicata dal token, o None se il token non vale."""
    try:
        pk = signing.loads(token or '', salt=SUCCESS_TOKEN_SALT, max_age=SUCCESS_TOKEN_MAX_AGE)
    except signing.BadSignature:
        return None
    return Appointment.objects.filter(pk=pk, status__in=PAID_STATUSES).first()


class PaymentResult:
    """
    Risultato di un'operazione di pagamento.
    
    problem: perché non si può dire al cliente né "confermato" né "annullato"
    (testi in payment_problem.html):
    - 'review': il denaro è stato preso, ma la prenotazione va verificata a mano
    - 'uncertain': PayPal non ha risposto, il denaro può essere stato preso
    - 'unmatched': nessuna prenotazione collegata all'ordine
    """
    
    def __init__(self, success: bool, redirect_url: str = None, 
                 payment_id: str = None, error: str = None, problem: str = None,
                 appointment_id: int = None):
        self.success = success
        self.redirect_url = redirect_url
        self.payment_id = payment_id
        self.error = error
        self.problem = problem
        self.appointment_id = appointment_id


# Dove si salva l'incasso: sono gli ID da cui partono i rimborsi
PAYMENT_ID_FIELDS = {'paypal': 'paypal_payment_id', 'stripe': 'stripe_payment_intent_id'}


def is_simulated(payment_id):
    """True se il pagamento l'ha creato la modalità demo: non c'è denaro vero."""
    return payment_id.startswith('demo_')


def record_payment(appointment_id, amount, payment_id, *, method, currency='EUR', mismatch='') -> PaymentResult:
    """
    Registra un incasso e conferma la prenotazione in attesa, una volta sola.
    
    Il blocco di riga mette in fila le richieste concorrenti: solo la prima
    conferma e invia l'email. Se l'incasso non corrisponde al dovuto (mismatch)
    o la prenotazione non è più in attesa, resta l'importo da verificare a mano:
    una seconda notifica dello stesso incasso non lo sblocca.
    
    Con l'importo si salvano metodo e payment_id realmente incassati, che possono
    non essere gli ultimi creati se il link di pagamento è aperto in due schede.
    """
    id_field = PAYMENT_ID_FIELDS[method]
    outcome = review = PaymentResult(success=False, error="Incasso da verificare", problem='review')
    confirmed = second_payment = False
    with transaction.atomic():
        try:
            appointment = Appointment.objects.select_for_update().filter(pk=appointment_id).first()
        except ValueError:  # numero malformato nei metadati di Stripe
            appointment = None
        if appointment:
            review.appointment_id = appointment.pk
            if appointment.status in PAID_STATUSES or appointment.amount_paid > 0:
                if appointment.status in PAID_STATUSES:
                    outcome = PaymentResult(success=True, payment_id=payment_id)
                if (appointment.payment_method, getattr(appointment, id_field)) == (method, payment_id):
                    return outcome
                # Un altro incasso: il primo resta, lo studio controlla
                second_payment = True
            else:
                mismatch = mismatch or _mismatch(appointment, amount, currency, method)
                if appointment.status == 'pending' and not mismatch:
                    appointment.status = 'confirmed'
                    confirmed = True
                else:
                    appointment.studio_notified_at = None  # l'avviso di un lead: quello dell'incasso deve partire
                appointment.amount_paid = amount
                appointment.payment_method = method
                setattr(appointment, id_field, payment_id)
                appointment.save(update_fields=[
                    'status', 'amount_paid', 'payment_method', id_field, 'studio_notified_at', 'updated_at'])
    
    if confirmed:
        _notify_confirmed(appointment)
        return PaymentResult(success=True, payment_id=payment_id)
    
    collected = _format_amount(amount, currency)
    if second_payment:
        mismatch = "la prenotazione risultava già confermata o pagata, il cliente può aver pagato due volte"
    if appointment and appointment.status == 'lead':
        mismatch = mismatch or "la richiesta era tra quelle da ricontattare, non in attesa di pagamento"
    reason = mismatch or (
        "la prenotazione era già stata annullata" if appointment
        else "la prenotazione non è più nel sito, era scaduta o è stata cancellata")
    logger.error(f"Pagamento {payment_id}: incassati {collected}, "
                 f"prenotazione {appointment_id} da verificare a mano ({reason})")
    _alert_studio('review', appointment, appointment_id, payment_id, reason, collected)
    return outcome


def _mismatch(appointment, amount, currency, method):
    """Perché l'incasso non corrisponde al dovuto, o stringa vuota se corrisponde."""
    if method == 'stripe' and appointment.payment_method != 'stripe':
        return "la prenotazione andava pagata con PayPal, non con Stripe"
    if (amount, currency) != (appointment.total_price, 'EUR'):
        return (f"incassati {_format_amount(amount, currency)}, "
                f"dovuti {_format_amount(appointment.total_price, 'EUR')}")
    return ''


def record_stripe_session(session) -> PaymentResult:
    """
    Registra una sessione Checkout, arrivata dal webhook o dal ritorno del cliente.
    Le stesse regole valgono per entrambi: vedi record_payment.
    """
    appointment_id = (session.get('metadata') or {}).get('appointment_id')
    if session.get('payment_status') != 'paid' or not appointment_id:
        return PaymentResult(success=False, error="Sessione non pagata o non di una prenotazione")
    return record_payment(
        appointment_id, Decimal(session['amount_total']) / 100, session.get('payment_intent') or session['id'],
        method='stripe', currency=session['currency'].upper())


def _alert_studio(problem, appointment, booking_number, payment_id, reason, amount=None):
    """
    Avvisa lo studio al massimo una volta al giorno per pagamento e problema.
    
    Il limite sta nella cache, che qui è in memoria di ogni processo gunicorn:
    chi ricarica a raffica produce al peggio un'email per processo. Se l'invio
    fallisce il limite si toglie, così la ricarica successiva riprova.
    """
    key = f'payment-alert-{problem}-{payment_id}'
    if not cache.add(key, True, STUDIO_ALERT_INTERVAL):
        return
    try:
        sent = email_service.send_payment_alert(appointment, booking_number, payment_id, amount, reason)
    except Exception as e:
        # Solo il tipo: gli errori SMTP riportano gli indirizzi
        logger.error(f"Avviso allo studio non inviato per la prenotazione {booking_number}: {type(e).__name__}")
        sent = False
    if not sent:
        cache.delete(key)
    elif problem == 'review' and appointment:
        Appointment.objects.filter(pk=appointment.pk).update(studio_notified_at=timezone.now())


def retry_payment_alerts(**only):
    """
    Ritenta gli avvisi non partiti per gli incassi da verificare. Come per i lead, quando
    un'altra email allo studio è appena partita e quindi la posta funziona. Quando invece
    il cliente ricarica la pagina, solo il suo: only è un filtro, ad esempio pk=1.
    
    Un importo su una prenotazione in attesa o da ricontattare è sempre da verificare.
    """
    missed = Appointment.objects.filter(
        status__in=('pending', 'lead'), amount_paid__gt=0, studio_notified_at=None, **only,
    ).exclude(paypal_payment_id='', stripe_payment_intent_id='').order_by('pk')
    for appointment in missed[:RETRIED_ALERTS]:
        amount, method = appointment.amount_paid, appointment.payment_method
        # Il motivo di allora non è salvato
        reason = _mismatch(appointment, amount, 'EUR', method) or (
            "l'incasso non era quello atteso, controllane importo, valuta e stato")
        _alert_studio('review', appointment, appointment.pk, getattr(appointment, PAYMENT_ID_FIELDS[method]),
                      reason, _format_amount(amount, 'EUR'))


def _format_amount(amount, currency):
    return f"{amount:.2f} {currency}".replace('.', ',')


def _notify_confirmed(appointment):
    """Avvisa cliente e studio. A pagamento fatto, un errore qui va solo nei log."""
    try:
        if email_service.send_booking_confirmation(appointment)['studio']:
            retry_payment_alerts()
    except Exception as e:
        logger.error(f"Email di conferma non inviate per la prenotazione {appointment.pk}: {type(e).__name__}")


class BasePaymentProvider(ABC):
    """Classe base per i provider di pagamento."""
    
    @abstractmethod
    def create_payment(self, request, appointment, data) -> PaymentResult:
        """Crea un pagamento e restituisce l'URL di redirect."""
        pass
    
    @abstractmethod
    def verify_webhook(self, request) -> dict:
        """Verifica e processa un webhook."""
        pass


class DemoStripeProvider(BasePaymentProvider):
    """Provider Stripe demo - simula sempre il pagamento con successo."""
    
    def create_payment(self, request, appointment, data) -> PaymentResult:
        # Genera un ID fittizio
        fake_session_id = f"demo_stripe_{uuid.uuid4().hex[:16]}"
        appointment.stripe_payment_intent_id = fake_session_id
        appointment.save()
        
        # Redirect diretto alla pagina di successo
        redirect_url = f'{request.build_absolute_uri(success_url(appointment))}&session_id={fake_session_id}'
        
        logger.info(f"[DEMO] Stripe payment created for appointment {appointment.id}")
        return PaymentResult(success=True, redirect_url=redirect_url, payment_id=fake_session_id)
    
    def verify_webhook(self, request) -> dict:
        # In demo mode, accetta tutto
        return {'status': 'demo_mode', 'valid': True}


class DemoPayPalProvider(BasePaymentProvider):
    """Provider PayPal demo - simula sempre il pagamento con successo."""
    
    def create_payment(self, request, appointment, data) -> PaymentResult:
        # Genera un ID fittizio
        fake_payment_id = f"demo_paypal_{uuid.uuid4().hex[:16]}"
        appointment.paypal_payment_id = fake_payment_id
        appointment.save()
        
        # Redirect diretto alla pagina di esecuzione con parametri fittizi
        execute_url = request.build_absolute_uri(
            f'/prenota/paypal/execute/?appointment_id={appointment.id}'
            f'&token={fake_payment_id}&PayerID=demo_payer'
        )
        
        logger.info(f"[DEMO] PayPal payment created for appointment {appointment.id}")
        return PaymentResult(success=True, redirect_url=execute_url, payment_id=fake_payment_id)
    
    def execute_payment(self, request, appointment) -> PaymentResult:
        order_id = appointment.paypal_payment_id
        if not (is_simulated(order_id) or appointment.status in PAID_STATUSES or appointment.amount_paid):
            # Un ordine vero, creato prima di passare in demo: qui nessuno lo incassa
            _alert_studio(
                'uncertain', appointment, appointment.pk, order_id,
                "il sito è in modalità demo ma questo ordine PayPal è vero: il sito non l'ha incassato e non ha "
                "confermato la prenotazione")
            return PaymentResult(
                success=False, error="Ordine vero in modalità demo", problem='uncertain', appointment_id=appointment.pk)
        
        # In demo mode, il pagamento è sempre confermato
        logger.info(f"[DEMO] PayPal payment executed for appointment {appointment.id}")
        return record_payment(
            appointment.pk, appointment.total_price, order_id, method='paypal')
    
    def verify_webhook(self, request) -> dict:
        return {'status': 'demo_mode', 'valid': True}


class RealStripeProvider(BasePaymentProvider):
    """Provider Stripe reale (sandbox o live in base alle chiavi)."""
    
    def __init__(self):
        import stripe
        self.stripe = stripe
        self.stripe.api_key = settings.STRIPE_SECRET_KEY
    
    def create_payment(self, request, appointment, data) -> PaymentResult:
        try:
            checkout_session = self.stripe.checkout.Session.create(
                payment_method_types=['card'],
                line_items=[{
                    'price_data': {
                        'currency': 'eur',
                        'unit_amount': appointment.total_price_cents,
                        'product_data': {
                            'name': 'Consulenza legale',
                            'description': f'Appuntamento {data["date"]} alle {data["time"]} ({appointment.duration_minutes} minuti)',
                        },
                    },
                    'quantity': 1,
                }],
                mode='payment',
                success_url=request.build_absolute_uri(success_url(appointment)) + '&session_id={CHECKOUT_SESSION_ID}',
                cancel_url=request.build_absolute_uri('/prenota/cancel/'),
                customer_email=appointment.email,
                metadata={'appointment_id': appointment.id}
            )
            
            # Il PaymentIntent nasce quando il cliente paga: lo salva record_payment
            appointment.stripe_payment_intent_id = checkout_session.payment_intent or ''
            appointment.save()
            
            return PaymentResult(success=True, redirect_url=checkout_session.url, 
                               payment_id=checkout_session.payment_intent)
        except self.stripe.error.StripeError as e:
            logger.error(f"Stripe payment creation failed: {type(e).__name__} {e.code or ''}")
            if isinstance(e, self.stripe.error.AuthenticationError):
                error = "Stripe ha rifiutato l'accesso del sito, le credenziali Stripe non sono valide"
            elif isinstance(e, self.stripe.error.APIConnectionError):
                error = "il sito non riesce a collegarsi a Stripe"
            else:
                error = "Stripe non ha accettato la richiesta di pagamento"
            return PaymentResult(success=False, error=error)
    
    def verify_webhook(self, request) -> dict:
        payload = request.body
        sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')
        
        try:
            event = self.stripe.Webhook.construct_event(
                payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
            )
            return {'valid': True, 'event': event}
        except ValueError:
            return {'valid': False, 'error': 'Invalid payload'}
        except self.stripe.error.SignatureVerificationError:
            return {'valid': False, 'error': 'Invalid signature'}


# Rifiuti che escludono un incasso: PayPal non conosce l'ordine, oppure dice che il
# pagamento non è riuscito o che pagatore, carta o studio non possono usarlo. Codici da
# https://developer.paypal.com/api/rest/reference/orders/v2/errors/ (Capture order).
# Per ogni altro codice, anche mai visto, decide l'ordine riletto: alcuni significano
# "incasso in corso" (ORDER_COMPLETION_IN_PROGRESS, AUTO_CAPTURE_ENABLED) o "già fatto"
# (ORDER_ALREADY_CAPTURED, DUPLICATE_INVOICE_ID).
NOT_COLLECTED_ISSUES = frozenset({
    'AUTH_CAPTURE_NOT_ENABLED',
    'CARD_BRAND_NOT_SUPPORTED',
    'CARD_CLOSED',
    'CARD_COUNTRY_NOT_SUPPORTED',
    'CARD_DATA_NOT_FOUND',
    'CARD_EXPIRED',
    'COMPLIANCE_VIOLATION',
    'CONTINGENCY_NOT_SUCCESSFUL',
    'DECLINED_DUE_TO_RELATED_TXN',
    'DOMESTIC_TRANSACTION_REQUIRED',
    'INSTRUMENT_DECLINED',
    'MAX_NUMBER_OF_PAYMENT_ATTEMPTS_EXCEEDED',
    'NOT_ENABLED_FOR_BANK_PROCESSING',
    'NOT_ENABLED_FOR_CARD_PROCESSING',
    'NOT_ENABLED_FOR_PAYMENT_SOURCE',
    'ORDER_NOT_APPROVED',
    'PAYEE_BLOCKED_TRANSACTION',
    'PAYEE_NOT_ENABLED_FOR_BANK_PROCESSING',
    'PAYEE_NOT_ENABLED_FOR_CARD_PROCESSING',
    'PAYER_ACCOUNT_LOCKED_OR_CLOSED',
    'PAYER_ACCOUNT_RESTRICTED',
    'PAYER_ACTION_REQUIRED',
    'PAYER_CANNOT_PAY',
    'PAYMENT_DENIED',
    'REDIRECT_PAYER_FOR_ALTERNATE_FUNDING',
    'REFERENCED_CARD_EXPIRED',
    'RESOURCE_NOT_FOUND',
    'TRANSACTION_BLOCKED_BY_PAYEE',
    'TRANSACTION_LIMIT_EXCEEDED',
    'TRANSACTION_RECEIVING_LIMIT_EXCEEDED',
    'TRANSACTION_REFUSED',
})


# Secondi in tutto, accesso compreso, per farsi dare da PayPal la pagina di pagamento.
# Intanto la prenotazione occupa lo slot, e se il server interrompe la richiesta i dati
# del cliente si perdono: meglio rinunciare, il cliente non può aver pagato e resta il lead.
CREATE_SECONDS = 9

# (collegamento, risposta) per incassare e per rileggere l'ordine. La risposta si aspetta
# a lungo: senza, non si sa se il denaro è stato preso. Se invece non ci si collega la
# richiesta non è partita, e aspettare oltre non serve.
COLLECT_TIMEOUT = (5, 30)


# Perché il pagamento non parte, nelle parole che legge lo studio
PAYPAL_DOWN = "PayPal in questo momento non funziona"
PAYPAL_REFUSAL = "PayPal non ha accettato la richiesta di pagamento"


class PayPalError(Exception):
    """
    Accesso rifiutato, o risposta di PayPal da cui non si capisce se il denaro è stato preso.
    """


class PayPalBusy(PayPalError):
    """PayPal sta già elaborando un'altra richiesta uguale, ad esempio un doppio clic."""


class RealPayPalProvider(BasePaymentProvider):
    """Provider PayPal reale usando API REST v2 (sandbox o live in base alla config)."""
    
    def __init__(self):
        import requests
        import time
        self.requests = requests
        self.time = time
        self.client_id = settings.PAYPAL_CLIENT_ID
        self.client_secret = settings.PAYPAL_CLIENT_SECRET
        
        self.base_url = payment_config.paypal_api_base
        self._access_token = None
        self._token_expires_at = 0
    
    def _timeout(self, deadline):
        """(collegamento, risposta) che insieme non superano la scadenza, se c'è."""
        if deadline is None:
            return COLLECT_TIMEOUT
        left = max(deadline - self.time.monotonic(), 1)
        connection = min(left / 2, 2)
        return connection, left - connection
    
    def _get_access_token(self, deadline=None):
        """Ottiene un access token OAuth2 da PayPal (con gestione scadenza)."""
        # Se il token esiste e non è scaduto (con 60 secondi di margine), riusalo
        if self._access_token and self.time.time() < (self._token_expires_at - 60):
            logger.debug(f"[PayPal] Riuso token esistente (scade: {self._token_expires_at})")
            return self._access_token
        
        logger.info(f"[PayPal] Richiesta nuovo token OAuth2 a {self.base_url}")
        
        auth_url = f'{self.base_url}/v1/oauth2/token'
        try:
            response = self.requests.post(
                auth_url,
                auth=(self.client_id, self.client_secret),
                headers={'Content-Type': 'application/x-www-form-urlencoded'},
                data={'grant_type': 'client_credentials'},
                timeout=self._timeout(deadline)
            )
        except Exception as e:
            logger.error(f"[PayPal] Errore richiesta token: {e}")
            raise
        
        if response.status_code != 200:
            logger.error(f"[PayPal] Autenticazione fallita: {self._error_details(response)[1]}")
            raise PayPalError(
                "PayPal ha rifiutato l'accesso del sito, le credenziali PayPal non sono valide"
                if response.status_code == 401 else PAYPAL_DOWN)
        
        token_data = response.json()
        self._access_token = token_data['access_token']
        # PayPal tokens durano tipicamente 9 ore (expires_in in secondi)
        expires_in = token_data.get('expires_in', 32400)
        self._token_expires_at = self.time.time() + expires_in
        
        logger.info(f"[PayPal] Token ottenuto, scade in {expires_in}s")
        
        return self._access_token
    
    def _headers(self, deadline=None):
        """Headers per le richieste API."""
        return {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {self._get_access_token(deadline)}'
        }
    
    def create_payment(self, request, appointment, data) -> PaymentResult:
        order_data = {
            "intent": "CAPTURE",
            "purchase_units": [{
                "reference_id": str(appointment.id),
                "description": f"Consulenza legale - Appuntamento {data['date']}",
                "amount": {
                    "currency_code": "EUR",
                    "value": f"{appointment.total_price:.2f}"
                }
            }],
            "application_context": {
                "return_url": request.build_absolute_uri(
                    f'/prenota/paypal/execute/?appointment_id={appointment.id}'
                ),
                "cancel_url": request.build_absolute_uri('/prenota/cancel/'),
                "brand_name": "Studio Legale",
                "user_action": "PAY_NOW"
            }
        }
        
        deadline = self.time.monotonic() + CREATE_SECONDS
        try:
            response = self.requests.post(
                f'{self.base_url}/v2/checkout/orders',
                headers=self._headers(deadline),
                json=order_data,
                timeout=self._timeout(deadline)
            )
            
            if response.status_code not in [200, 201]:
                logger.error(f"PayPal create order failed: {self._error_details(response)[1]}")
                return PaymentResult(success=False, error=(
                    PAYPAL_DOWN if response.status_code >= 500 else PAYPAL_REFUSAL))
            
            order = response.json()
            # Se intanto un'altra scheda ha pagato, l'ordine incassato non va sostituito
            if not Appointment.objects.filter(
                pk=appointment.pk, status='pending', amount_paid=0
            ).update(paypal_payment_id=order['id'], updated_at=timezone.now()):
                return PaymentResult(success=False, error="la prenotazione non è più in attesa di pagamento")
            
            # Trova l'URL di approvazione
            for link in order.get('links', []):
                if link['rel'] == 'approve':
                    return PaymentResult(success=True, redirect_url=link['href'], 
                                       payment_id=order['id'])
            
            logger.error(f"PayPal: manca l'indirizzo di approvazione dell'ordine {order['id']}")
            return PaymentResult(success=False, error=PAYPAL_REFUSAL)
            
        except PayPalError as e:
            return PaymentResult(success=False, error=str(e))
        except self.requests.exceptions.RequestException as e:
            logger.error(f"PayPal connection error: {type(e).__name__}")
            return PaymentResult(success=False, error="il sito non riesce a collegarsi a PayPal")
    
    def execute_payment(self, request, appointment) -> PaymentResult:
        """
        Incassa l'ordine approvato dal cliente. Si può ripetere senza danni.
        
        Mentre si aspetta PayPal (fino a 30 secondi a chiamata) non resta aperta
        nessuna transazione. Due richieste insieme possono quindi chiedere entrambe
        la cattura: PayPal incassa un ordine una volta sola e record_payment
        conferma una volta sola.
        """
        pk, order_id = appointment.pk, appointment.paypal_payment_id
        try:
            with transaction.atomic():
                appointment = Appointment.objects.select_for_update().filter(pk=pk).first()
                if appointment is None:
                    return PaymentResult(success=False, error="Prenotazione assente", problem='unmatched')
                if appointment.status in PAID_STATUSES:
                    return PaymentResult(success=True, payment_id=order_id)
                if appointment.amount_paid == 0:
                    # Rinnova updated_at: la pulizia delle prenotazioni ferme non la
                    # cancella mentre si incassa, né subito dopo una risposta persa
                    appointment.save(update_fields=['updated_at'])
            
            if appointment.amount_paid > 0:
                retry_payment_alerts(pk=pk)
                return PaymentResult(
                    success=False, error="Incasso da verificare", problem='review', appointment_id=pk)
            if appointment.status != 'pending':
                # Annullata o da ricontattare: non si incassa, ma una cattura precedente può essere riuscita
                order = self._get_order(order_id)
            else:
                order = self._capture_order(order_id)
            return self._settle(order, appointment, order_id)
        
        except Exception as e:
            # Solo il tipo: il testo di un errore del DB può contenere la riga
            logger.error(f"PayPal: esito incerto per l'ordine {order_id}, prenotazione {pk}: {type(e).__name__}")
            if Appointment.objects.filter(pk=pk, status__in=PAID_STATUSES).exists():
                return PaymentResult(success=True, payment_id=order_id)  # doppio clic: ha confermato l'altra
            if not isinstance(e, PayPalBusy):  # se serve, avvisa l'altra richiesta
                _alert_studio(
                    'uncertain', appointment, pk, order_id,
                    "PayPal non ha dato una risposta certa, non si sa se il denaro è stato preso. Se poi "
                    "arriva l'email \"Nuova prenotazione\" per questo cliente, non serve fare nulla")
            return PaymentResult(success=False, error="Esito incerto", problem='uncertain', appointment_id=pk)
    
    def _capture_order(self, order_id):
        """L'ordine dopo la cattura, incassato o no. PayPalError se l'esito non si sa."""
        response = self.requests.post(
            f'{self.base_url}/v2/checkout/orders/{order_id}/capture',
            headers={
                **self._headers(),
                # Uguale a ogni tentativo: PayPal riconosce la ripetizione
                'PayPal-Request-Id': f'capture-{order_id}',
                'Prefer': 'return=representation',
            },
            timeout=COLLECT_TIMEOUT
        )
        if response.status_code in (200, 201):
            order = response.json()
            if order.get('status') == 'COMPLETED' and not self._captures(order):
                return self._get_order(order_id)
            return order
        
        issues, summary = self._error_details(response)
        if 'ORDER_ALREADY_CAPTURED' not in issues:
            logger.error(f"PayPal: cattura dell'ordine {order_id} non riuscita: {summary}")
        if NOT_COLLECTED_ISSUES.intersection(issues):
            return {}  # rifiuto definitivo: nessun incasso
        if response.status_code == 422:
            order = self._get_order(order_id)
            if self._captures(order):
                return order
        raise (PayPalBusy if 'PREVIOUS_REQUEST_IN_PROGRESS' in issues else PayPalError)(summary)
    
    def _get_order(self, order_id):
        response = self.requests.get(
            f'{self.base_url}/v2/checkout/orders/{order_id}',
            headers=self._headers(),
            timeout=COLLECT_TIMEOUT
        )
        if response.status_code != 200:
            summary = self._error_details(response)[1]
            logger.error(f"PayPal: lettura dell'ordine {order_id} non riuscita: {summary}")
            raise PayPalError(summary)
        return response.json()
    
    def _settle(self, order, appointment, order_id) -> PaymentResult:
        """Registra l'importo incassato e conferma solo se è esattamente il dovuto."""
        captures = self._captures(order)
        if not captures and order.get('status') == 'COMPLETED':
            raise PayPalError("Ordine completato senza catture")
        
        captures = [capture for capture in captures if capture['status'] not in ('DECLINED', 'FAILED')]
        if not captures:
            return PaymentResult(success=False, error="Pagamento non incassato")
        
        amount = sum(Decimal(capture['amount']['value']) for capture in captures)
        currencies = {capture['amount']['currency_code'] for capture in captures}
        statuses = {capture['status'] for capture in captures}
        
        mismatch = ''
        if not self._belongs_to(order, appointment, order_id):
            mismatch = "l'ordine riguarda un'altra prenotazione"
        elif statuses != {'COMPLETED'}:
            mismatch = f"PayPal non ha completato l'incasso (stato {'/'.join(sorted(statuses))})"
        return record_payment(appointment.pk, amount, order_id, method='paypal',
                              currency='/'.join(sorted(currencies)), mismatch=mismatch)
    
    @staticmethod
    def _captures(order):
        return [capture for unit in order.get('purchase_units', [])
                for capture in unit.get('payments', {}).get('captures', [])]
    
    @staticmethod
    def _belongs_to(order, appointment, order_id):
        """True se l'ordine è quello creato da create_payment per la prenotazione."""
        references = [unit.get('reference_id') for unit in order.get('purchase_units', [])]
        return order.get('id') == order_id and references == [str(appointment.pk)]
    
    @staticmethod
    def _error_details(response):
        """Codici d'errore e riepilogo per i log, senza il corpo: può contenere dati personali."""
        try:
            body = response.json()
        except ValueError:
            body = {}
        # Il nome conta come codice: i 404 possono non avere dettagli
        issues = [body.get('name'), *(detail.get('issue') for detail in body.get('details', []))]
        return issues, (f"HTTP {response.status_code} {body.get('error') or ''} "
                        f"{issues} debug_id={body.get('debug_id')}")
    
    def verify_webhook(self, request) -> dict:
        # PayPal webhook verification
        return {'valid': True}


class PaymentService:
    """
    Servizio principale per la gestione dei pagamenti.
    Seleziona automaticamente il provider in base a PAYMENT_MODE.
    """
    
    def __init__(self):
        self._providers = {}
    
    @property
    def mode(self):
        return payment_config.payment_mode
    
    def get_provider(self, payment_method: str) -> BasePaymentProvider:
        """Restituisce il provider appropriato per il metodo di pagamento."""
        cache_key = f"{self.mode}_{payment_method}"
        
        if cache_key not in self._providers:
            if self.mode == 'demo':
                if payment_method == 'stripe':
                    self._providers[cache_key] = DemoStripeProvider()
                else:
                    self._providers[cache_key] = DemoPayPalProvider()
            else:
                # sandbox e live usano gli stessi provider, le chiavi API determinano l'ambiente
                if payment_method == 'stripe':
                    self._providers[cache_key] = RealStripeProvider()
                else:
                    self._providers[cache_key] = RealPayPalProvider()
        
        return self._providers[cache_key]
    
    def create_payment(self, request, appointment, data) -> PaymentResult:
        """
        Crea un pagamento usando il provider appropriato.
        
        Se non parte, error dice perché in italiano semplice: lo legge lo studio. Senza
        l'indirizzo di pagamento il cliente non può pagare, quindi non si è incassato nulla.
        """
        if not payment_config.any_payment_enabled:
            return PaymentResult(success=False, error="il pagamento online è spento nella configurazione del sito")
        try:
            provider = self.get_provider(appointment.payment_method)
            return provider.create_payment(request, appointment, data)
        except Exception as e:
            # Solo il tipo: il testo può contenere chiavi o dati del cliente
            logger.error(f"Pagamento non creato per la prenotazione {appointment.pk}: {type(e).__name__}")
            return PaymentResult(success=False, error="errore imprevisto del sito")
    
    def execute_payment(self, request, appointment) -> PaymentResult:
        """Incassa e conferma un pagamento PayPal. Stripe conferma da sé (views)."""
        provider = self.get_provider(appointment.payment_method)
        return provider.execute_payment(request, appointment)
    
    def verify_webhook(self, request, payment_method: str) -> dict:
        """Verifica un webhook."""
        provider = self.get_provider(payment_method)
        return provider.verify_webhook(request)
    
    @property
    def is_demo(self) -> bool:
        """Restituisce True se siamo in modalità demo."""
        return self.mode == 'demo'
    
    @property
    def is_sandbox(self) -> bool:
        """Restituisce True se siamo in modalità sandbox."""
        return self.mode == 'sandbox'
    
    @property
    def is_live(self) -> bool:
        """Restituisce True se siamo in modalità live."""
        return self.mode == 'live'


# Istanza singleton del servizio
payment_service = PaymentService()


def refund_payment(appointment):
    """
    Esegue il rimborso per un appuntamento.
    
    Returns:
        dict: {'success': True/False, 'refund_id': str, 'error': str}, più
        'simulated': True se la modalità demo non ha restituito denaro
    """
    from django.utils import timezone
    
    if not appointment.can_refund:
        return {'success': False, 'error': 'Appuntamento non rimborsabile'}
    
    if not payment_config.is_demo_mode and appointment.payment_method not in payment_config.enabled_methods:
        provider = 'Stripe' if appointment.payment_method == 'stripe' else 'PayPal'
        return {'success': False, 'error': f'{provider} è spento nella configurazione del sito: '
                                           f'fai il rimborso direttamente dal tuo account {provider}.'}
    
    try:
        if payment_config.is_demo_mode:
            result = _refund_demo(appointment)
        elif appointment.payment_method == 'stripe':
            result = _refund_stripe(appointment)
        elif appointment.payment_method == 'paypal':
            result = _refund_paypal(appointment)
        else:
            return {'success': False, 'error': f'Metodo pagamento non supportato: {appointment.payment_method}'}
        
        if result['success']:
            appointment.refund_id = result['refund_id']
            appointment.refunded_at = timezone.now()
            appointment.save(update_fields=['refund_id', 'refunded_at'])
            logger.info(f"Rimborso completato per appuntamento {appointment.id}: {result['refund_id']}")
        
        return result
        
    except Exception as e:
        logger.error(f"Errore rimborso appuntamento {appointment.id}: {e}")
        return {'success': False, 'error': str(e)}


def _refund_demo(appointment):
    """
    Rimborso simulato, solo per i pagamenti simulati. Un pagamento vero risulterebbe
    rimborsato senza esserlo, e in modalità live non si potrebbe più rimborsare.
    """
    if not is_simulated(getattr(appointment, PAYMENT_ID_FIELDS[appointment.payment_method])):
        return {'success': False, 'error': 'il sito è in modalità demo ma questo pagamento non è simulato. '
                                           'Nessun denaro è stato restituito.'}
    logger.info(f"[DEMO] Refund simulated for appointment {appointment.id}")
    return {'success': True, 'refund_id': f'demo_refund_{uuid.uuid4().hex[:16]}', 'simulated': True}


def _refund_stripe(appointment):
    """Esegue rimborso Stripe."""
    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY
    
    try:
        refund = stripe.Refund.create(
            payment_intent=appointment.stripe_payment_intent_id,
            reason='requested_by_customer'
        )
        return {'success': True, 'refund_id': refund.id}
    except stripe.error.StripeError as e:
        return {'success': False, 'error': str(e)}


def _refund_paypal(appointment):
    """Esegue rimborso PayPal."""
    import requests
    
    provider = RealPayPalProvider()
    
    try:
        # PayPal richiede capture_id, non order_id
        # Prima recuperiamo i dettagli dell'ordine per ottenere capture_id
        order_response = requests.get(
            f'{provider.base_url}/v2/checkout/orders/{appointment.paypal_payment_id}',
            headers=provider._headers(),
            timeout=30
        )
        
        if order_response.status_code != 200:
            return {'success': False, 'error': f'Ordine non trovato: {order_response.status_code}'}
        
        order_data = order_response.json()
        
        # Trova il capture_id
        capture_id = None
        for pu in order_data.get('purchase_units', []):
            for capture in pu.get('payments', {}).get('captures', []):
                capture_id = capture.get('id')
                break
        
        if not capture_id:
            return {'success': False, 'error': 'Capture ID non trovato'}
        
        # Esegui rimborso
        refund_response = requests.post(
            f'{provider.base_url}/v2/payments/captures/{capture_id}/refund',
            headers=provider._headers(),
            json={},  # Rimborso completo
            timeout=30
        )
        
        if refund_response.status_code in [200, 201]:
            refund_data = refund_response.json()
            return {'success': True, 'refund_id': refund_data.get('id', capture_id)}
        else:
            return {'success': False, 'error': f'Rimborso fallito: {refund_response.text}'}
            
    except Exception as e:
        return {'success': False, 'error': str(e)}


def send_payment_link(appointment, request=None):
    """
    Invia il link di pagamento via email al cliente.
    
    Returns:
        bool: True se l'email è stata inviata
    """
    if not appointment.can_send_payment_link:
        return False
    
    payment_url = appointment.get_payment_link_url(request)
    
    return email_service.send_payment_link_email(appointment, payment_url)
