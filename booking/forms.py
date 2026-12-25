from django import forms
from wagtail.admin.forms import WagtailAdminModelForm

from .payment_config import payment_config


class PaymentMethodMixin:
    """
    Toglie Stripe dai metodi di pagamento quando è spento. Resta sulle prenotazioni
    già pagate con la carta: è il metodo con cui si rimborsano.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        paid_by_card = self.instance.payment_method == 'stripe' and self.instance.amount_paid
        if 'payment_method' in self.fields and not (payment_config.stripe_enabled or paid_by_card):
            field = self.fields['payment_method']
            field.choices = [(value, label) for value, label in field.choices if value != 'stripe']


class AppointmentForm(PaymentMethodMixin, WagtailAdminModelForm):
    """Modulo delle prenotazioni nell'admin di Wagtail."""


class AppointmentAdminForm(PaymentMethodMixin, forms.ModelForm):
    """Modulo delle prenotazioni nell'admin di Django."""
