"""
PaymentConfig - Configurazione flessibile per metodi di pagamento.

Gestisce STRIPE_MODE e PAYPAL_MODE con valori: sandbox | live | off
- off: nasconde il pulsante dalla pagina prenotazione
- sandbox: usa API di test
- live: usa API di produzione
Un valore mancante o sconosciuto vale off.

Se entrambi sono off, la richiesta resta come lead e lo studio ricontatta il cliente.
"""
import re

from django.conf import settings

# Forma dei segreti veri di Stripe. I segnaposto della documentazione (whsec_xxx,
# whsec_your_secret) sono pubblici: chi li conosce può firmare eventi falsi.
_STRIPE_WEBHOOK_SECRET = re.compile(r'whsec_(?!(.)\1+$)[A-Za-z0-9+/=]{24,}')


def _mode(name):
    """Una modalità dai settings. Nel .env capitano spazi e maiuscole."""
    return (getattr(settings, name, None) or '').strip().lower()


def _provider_mode(name):
    mode = _mode(name)
    return mode if mode in ('sandbox', 'live') else 'off'


class PaymentConfig:
    """
    Configurazione centralizzata per i metodi di pagamento.
    
    Uso:
        config = PaymentConfig()
        if config.stripe_enabled:
            # mostra pulsante Stripe
        if config.payment_deferred:
            # mostra messaggio "pagamento in seguito"
    """
    
    @property
    def stripe_mode(self) -> str:
        """Ritorna la modalità Stripe: sandbox, live, o off."""
        return _provider_mode('STRIPE_MODE')
    
    @property
    def paypal_mode(self) -> str:
        """Ritorna la modalità PayPal: sandbox, live, o off."""
        return _provider_mode('PAYPAL_MODE')
    
    @property
    def payment_mode(self) -> str:
        """
        Ritorna la modalità pagamento globale: demo o live.
        
        La demo conferma senza incassare, quindi vale solo se è scritta.
        """
        return _mode('PAYMENT_MODE') or 'live'
    
    # === Provider enabled flags ===
    
    @property
    def stripe_enabled(self) -> bool:
        """True se Stripe è abilitato (non off)."""
        return self.stripe_mode != 'off'
    
    @property
    def stripe_webhook_secret_is_real(self) -> bool:
        """True se la firma dei webhook è affidabile: segreto né vuoto né segnaposto."""
        secret = getattr(settings, 'STRIPE_WEBHOOK_SECRET', '') or ''
        return bool(_STRIPE_WEBHOOK_SECRET.fullmatch(secret))
    
    @property
    def paypal_enabled(self) -> bool:
        """True se PayPal è abilitato (non off)."""
        return self.paypal_mode != 'off'
    
    @property
    def enabled_methods(self) -> list:
        """Metodi di pagamento abilitati, con i nomi usati in Appointment.payment_method."""
        return [method for method, enabled in (
            ('paypal', self.paypal_enabled), ('stripe', self.stripe_enabled)) if enabled]
    
    @property
    def default_method(self) -> str:
        """Metodo proposto se nessuno ha scelto: PayPal, a meno che sia acceso solo Stripe."""
        return next(iter(self.enabled_methods), 'paypal')
    
    @property
    def any_payment_enabled(self) -> bool:
        """True se almeno un metodo di pagamento è abilitato."""
        return self.stripe_enabled or self.paypal_enabled
    
    @property
    def payment_deferred(self) -> bool:
        """True se il pagamento è differito (entrambi off)."""
        return not self.any_payment_enabled
    
    # === Mode flags ===
    
    @property
    def is_demo_mode(self) -> bool:
        """True se siamo in modalità demo (simula pagamenti)."""
        return self.payment_mode == 'demo'
    
    @property
    def stripe_is_live(self) -> bool:
        """True se Stripe usa l'ambiente di produzione."""
        return self.stripe_mode == 'live'
    
    @property
    def paypal_is_live(self) -> bool:
        """True se PayPal usa l'ambiente di produzione."""
        return self.paypal_mode == 'live'
    
    # === API endpoints ===
    
    @property
    def paypal_api_base(self) -> str:
        """Ritorna l'URL base delle API PayPal."""
        if self.paypal_mode == 'live':
            return 'https://api-m.paypal.com'
        return 'https://api-m.sandbox.paypal.com'
    
    # === Serialization ===
    
    def to_dict(self) -> dict:
        """Converte la configurazione in dict per i template."""
        return {
            'stripe_enabled': self.stripe_enabled,
            'paypal_enabled': self.paypal_enabled,
            'any_payment_enabled': self.any_payment_enabled,
            'payment_deferred': self.payment_deferred,
            'is_demo_mode': self.is_demo_mode,
            'stripe_is_live': self.stripe_is_live,
            'paypal_is_live': self.paypal_is_live,
            'stripe_mode': self.stripe_mode,
            'paypal_mode': self.paypal_mode,
        }


# Singleton per uso globale
payment_config = PaymentConfig()
