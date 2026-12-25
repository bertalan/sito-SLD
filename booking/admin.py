import logging

from django.contrib import admin
from django.contrib import messages
from django.utils.html import format_html
from .forms import AppointmentAdminForm
from .models import Appointment
from .email_service import send_booking_confirmation

logger = logging.getLogger(__name__)


# Per ogni esito, (email al cliente, email allo studio), come dirlo allo studio
RESEND_MESSAGES = {
    (True, True): (messages.SUCCESS, "✓ Email inviate a cliente e studio per {count} appuntamento/i."),
    (False, True): (messages.WARNING, "Email inviata solo allo studio, il cliente non l'ha ricevuta: {names}."),
    (True, False): (messages.WARNING, "Email inviata solo al cliente, lo studio non l'ha ricevuta: {names}."),
    (False, False): (messages.ERROR, "✗ Nessuna email inviata, riprova più tardi: {names}."),
    'lead': (messages.ERROR, "✗ Nessuna email inviata, la richiesta è ancora da ricontattare: {names}."),
}


def resend_confirmation_email(modeladmin, request, queryset):
    """Azione admin per re-inviare le email di conferma, anche dalla lista di Wagtail."""
    outcomes = {}
    for appointment in queryset:
        try:
            result = send_booking_confirmation(appointment)
            outcome = 'lead' if appointment.status == 'lead' else (result['client'], result['studio'])
        except Exception as e:
            logger.error(f"Email non reinviate per la prenotazione {appointment.pk}: {type(e).__name__}")
            outcome = (False, False)
        outcomes.setdefault(outcome, []).append(
            f"{appointment.first_name} {appointment.last_name}, {appointment.date:%d/%m/%Y} {appointment.time:%H:%M}")

    for outcome, names in outcomes.items():
        level, text = RESEND_MESSAGES[outcome]
        # format_html: Wagtail non fa l'escape dei messaggi, e i nomi li scrive il cliente
        messages.add_message(request, level, format_html(text, count=len(names), names='; '.join(names)))

resend_confirmation_email.short_description = "📧 Reinvia email di conferma"
resend_confirmation_email.allowed_permissions = ('change',)


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    form = AppointmentAdminForm
    list_display = ['first_name', 'last_name', 'date', 'time', 'allegati_count', 'status', 'created_at']
    list_filter = ['status', 'date']
    search_fields = ['first_name', 'last_name', 'email']
    readonly_fields = ['created_at', 'updated_at', 'stripe_payment_intent_id', 'allegati_count']
    ordering = ['-date', '-time']
    actions = [resend_confirmation_email]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        obj.keep_for_the_studio()
    
    @admin.display(description='📎 Allegati')
    def allegati_count(self, obj):
        count = obj.attachments.count()
        if count == 0:
            return '—'
        return f'✓ {count}'
