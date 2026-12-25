"""
Stripe per i test: sessioni nella forma dell'API e webhook firmati davvero.
"""
import hashlib
import hmac
import json
import time

import stripe
from django.test import override_settings

# Stessa forma dei segreti veri, valore inventato
WEBHOOK_SECRET = 'whsec_5TqZ8mVb2RkLx9WcYp4HsNd7FgJ3aEuK'

active_stripe = override_settings(
    STRIPE_MODE='sandbox', STRIPE_SECRET_KEY='sk_test_1', STRIPE_WEBHOOK_SECRET=WEBHOOK_SECRET,
)


def stripe_session(appointment, **fields):
    """Sessione Checkout pagata per intero, come la restituisce Stripe."""
    return stripe.checkout.Session.construct_from({
        'id': 'cs_test_1',
        'object': 'checkout.session',
        'mode': 'payment',
        'status': 'complete',
        'payment_status': 'paid',
        'payment_intent': f'pi_collected{appointment.pk}',
        'amount_total': appointment.total_price_cents,
        'currency': 'eur',
        'metadata': {'appointment_id': str(appointment.pk)},
        **fields,
    }, 'sk_test_1')


def post_webhook(client, session, secret=WEBHOOK_SECRET, **headers):
    """Invia l'evento al sito con la firma HMAC che Stripe calcola dal segreto."""
    payload = json.dumps({
        'id': 'evt_1', 'object': 'event', 'type': 'checkout.session.completed',
        'data': {'object': session.to_dict_recursive()},
    })
    now = int(time.time())
    signature = hmac.new(secret.encode(), f'{now}.{payload}'.encode(), hashlib.sha256).hexdigest()
    return client.post('/prenota/webhook/', payload, content_type='application/json',
                       **{'HTTP_STRIPE_SIGNATURE': f't={now},v1={signature}', **headers})
