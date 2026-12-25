"""
PayPal finto per i test: sostituisce solo requests.post e requests.get.

Le risposte hanno la forma dell'API Orders v2. Un indirizzo non previsto fa
fallire il test, quindi da qui non può uscire nessuna chiamata verso PayPal.
"""
import copy
import json
import threading
from datetime import timedelta
from unittest.mock import patch

import requests
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from booking.payment_service import PaymentService
from tests.factories import AvailabilityRuleFactory, SiteSettingsFactory

API = 'https://api-m.sandbox.paypal.com'
PAYER_EMAIL = 'pagatore@example.com'


def _response(status_code, body):
    response = requests.Response()
    response.status_code = status_code
    response.headers['Content-Type'] = 'application/json'
    response._content = json.dumps(body).encode()
    return response


def paypal_error(status_code, name, issue=None):
    """issue: il codice preciso, che in alcune risposte manca."""
    body = {
        'name': name,
        'message': 'The requested action could not be performed.',
        'debug_id': 'f7a1b2c3d4e5f',
        'links': [],
    }
    if issue:
        body['details'] = [{'issue': issue, 'description': f'Descrizione che cita {PAYER_EMAIL}.'}]
    return _response(status_code, body)


class FakePayPal:
    """
    Ordini tenuti in memoria. Per i casi difficili della cattura:

    - refuse_access, refuse_order: risposta o eccezione alla richiesta di accesso o di nuovo ordine
    - during_create, during_capture: funzioni eseguite mentre il sito aspetta la risposta
    - fail_capture(): la prossima cattura risponde male o non risponde
    - replays: come PayPal, ripete la risposta già data allo stesso
      PayPal-Request-Id; se False risponde ORDER_ALREADY_CAPTURED
    - conflicts: come PayPal, risponde 409 a una seconda cattura dello stesso
      ordine mentre la prima è in corso; conflict_answered lo segnala
    - minimal: la risposta di cattura non contiene i dettagli dell'incasso
    """

    def __init__(self):
        self.orders = {}
        self.calls = []
        self.request_ids = []
        self.refunds = []
        self.capture_status = 'COMPLETED'
        self.refuse_access = None
        self.refuse_order = None
        self.during_create = None
        self.during_capture = None
        self.replays = True
        self.minimal = False
        self.conflicts = False
        self.conflict_answered = threading.Event()
        self._capturing = set()
        self._failure = None
        self._answers = {}
        self._lock = threading.Lock()

    def add_order(self, appointment, *, approved=True):
        """Ordine già creato per la prenotazione, come dopo il checkout."""
        self.orders[appointment.paypal_payment_id] = {
            'id': appointment.paypal_payment_id,
            'intent': 'CAPTURE',
            'status': 'APPROVED' if approved else 'CREATED',
            'purchase_units': [{
                'reference_id': str(appointment.pk),
                'amount': {'currency_code': 'EUR', 'value': f'{appointment.total_price:.2f}'},
            }],
        }
        return self.orders[appointment.paypal_payment_id]

    def approve(self, order_id):
        """Il cliente autorizza il pagamento sulla pagina di PayPal."""
        self.orders[order_id]['status'] = 'APPROVED'

    def fail_capture(self, failure, *, collected=False):
        """failure: eccezione o risposta. collected: il denaro è stato preso comunque."""
        self._failure = (failure, collected)

    @property
    def captures(self):
        """Richieste di cattura ricevute."""
        return [url for method, url in self.calls
                if method == 'POST' and url.endswith('/capture')]

    def post(self, url, **kwargs):
        self.calls.append(('POST', url))
        if url == f'{API}/v1/oauth2/token':
            if self.refuse_access is not None:
                return self._fail(self.refuse_access)
            return _response(200, {
                'access_token': 'A21AAtest', 'token_type': 'Bearer', 'expires_in': 32400,
            })
        if url == f'{API}/v2/checkout/orders':
            return self._create(kwargs['json'])
        if url.startswith(f'{API}/v2/checkout/orders/') and url.endswith('/capture'):
            return self._capture(url.split('/')[-2], kwargs['headers'].get('PayPal-Request-Id'))
        if url.startswith(f'{API}/v2/payments/captures/') and url.endswith('/refund'):
            capture_id = url.split('/')[-2]
            self.refunds.append(capture_id)
            return _response(201, {'id': f'REF{capture_id}', 'status': 'COMPLETED'})
        raise AssertionError(f'POST non prevista: {url}')

    def get(self, url, **kwargs):
        self.calls.append(('GET', url))
        if url.startswith(f'{API}/v2/checkout/orders/'):
            return _response(200, self.orders[url.split('/')[-1]])
        raise AssertionError(f'GET non prevista: {url}')

    def _create(self, order):
        if self.during_create:
            self.during_create()
        if self.refuse_order is not None:
            return self._fail(self.refuse_order)
        order_id = f'NEWORDER{len(self.orders):09d}'
        self.orders[order_id] = {
            'id': order_id,
            'intent': order['intent'],
            'status': 'CREATED',
            'purchase_units': order['purchase_units'],
        }
        return _response(201, {
            'id': order_id,
            'status': 'CREATED',
            'links': [
                {'href': f'{API}/v2/checkout/orders/{order_id}', 'rel': 'self', 'method': 'GET'},
                {'href': f'https://www.sandbox.paypal.com/checkoutnow?token={order_id}',
                 'rel': 'approve', 'method': 'GET'},
            ],
        })

    def _capture(self, order_id, request_id):
        with self._lock:
            if self.conflicts and order_id in self._capturing:
                self.conflict_answered.set()
                return paypal_error(409, 'RESOURCE_CONFLICT', 'PREVIOUS_REQUEST_IN_PROGRESS')
            self._capturing.add(order_id)
        try:
            return self._capture_one(order_id, request_id)
        finally:
            self._capturing.discard(order_id)

    def _capture_one(self, order_id, request_id):
        self.request_ids.append(request_id)
        if self.during_capture:
            self.during_capture()
        if self._failure:
            (failure, collected), self._failure = self._failure, None
            if collected:
                with self._lock:
                    self._collect(order_id, request_id)
            return self._fail(failure)
        with self._lock:
            return self._collect(order_id, request_id)

    @staticmethod
    def _fail(failure):
        if isinstance(failure, Exception):
            raise failure
        return failure

    def _collect(self, order_id, request_id):
        order = self.orders.get(order_id)
        if order is None:
            return paypal_error(404, 'RESOURCE_NOT_FOUND', 'INVALID_RESOURCE_ID')
        if self.replays and request_id and request_id in self._answers:
            return self._answers[request_id]
        if order['status'] == 'CREATED':
            return paypal_error(422, 'UNPROCESSABLE_ENTITY', 'ORDER_NOT_APPROVED')
        if order['status'] == 'COMPLETED':
            return paypal_error(422, 'UNPROCESSABLE_ENTITY', 'ORDER_ALREADY_CAPTURED')

        unit = order['purchase_units'][0]
        order['status'] = 'COMPLETED'
        order['payer'] = {
            'name': {'given_name': 'Paola', 'surname': 'Pagatrice'},
            'email_address': PAYER_EMAIL, 'payer_id': 'QYR5Z8XDVJNXQ',
        }
        unit['payments'] = {'captures': [{
            'id': f'CAP{order_id}',
            'status': self.capture_status,
            'amount': dict(unit['amount']),
            'final_capture': True,
        }]}
        answer = copy.deepcopy(order)
        if self.minimal:
            del answer['purchase_units'][0]['payments']
        self._answers[request_id] = _response(201, answer)
        return self._answers[request_id]


class PaymentTestMixin:
    """Servizio di pagamento nuovo a ogni test: quello del sito ricorda la modalità."""

    def setUp(self):
        super().setUp()
        service = patch('booking.views.payment_service', PaymentService())
        service.start()
        self.addCleanup(service.stop)
        cache.clear()  # il limite agli avvisi
        SiteSettingsFactory()

    @property
    def alerts(self):
        """Avvisi allo studio per pagamenti da verificare."""
        return [email for email in mail.outbox if email.subject.startswith('Pagamento da verificare')]

    @property
    def confirmations(self):
        """Tutte le altre email: conferme a cliente e studio."""
        return [email for email in mail.outbox if email not in self.alerts]

    def checkout(self, method, **data):
        """Invia il modulo di prenotazione per un giorno aperto. method None: senza il metodo."""
        day = timezone.localdate() + timedelta(days=7)
        day -= timedelta(days=day.weekday() == 6)  # la domenica è chiusa
        AvailabilityRuleFactory(weekday=day.weekday())
        response = self.client_class().post('/prenota/checkout/', json.dumps({
            'first_name': 'Anna', 'last_name': 'Verdi', 'email': 'anna@example.com',
            'phone': '+39 06 1234567', 'date': day.isoformat(), 'time': '10:00',
            **({'payment_method': method} if method else {}), **data,
        }), content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['url']

    def return_from_paypal(self, appointment, **params):
        """Il redirect con cui PayPal rimanda il cliente al sito."""
        return self.client_class().get('/prenota/paypal/execute/', {
            'appointment_id': appointment.pk,
            'token': appointment.paypal_payment_id,
            'PayerID': 'QYR5Z8XDVJNXQ',
            **params,
        })

    def assert_not_confirmed(self, appointment, response, status='pending'):
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, status)
        self.assertEqual(self.confirmations, [])
        self.assertNotIn('/prenota/success/', response.get('Location', ''))


class LivePaymentMixin(PaymentTestMixin):
    """Pagamenti veri, con PayPal finto al confine HTTP."""

    def setUp(self):
        super().setUp()
        self.paypal = FakePayPal()
        for name in ('post', 'get'):
            http = patch(f'requests.{name}', getattr(self.paypal, name))
            http.start()
            self.addCleanup(http.stop)


live_payments = override_settings(
    PAYMENT_MODE='live', STRIPE_MODE='off', PAYPAL_MODE='sandbox',
    PAYPAL_CLIENT_ID='test-client', PAYPAL_CLIENT_SECRET='test-secret',
)


class PaymentTestCase(PaymentTestMixin, TestCase):
    pass


@live_payments
class LivePaymentTestCase(LivePaymentMixin, TestCase):
    pass
