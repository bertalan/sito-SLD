import logging

from django.contrib import admin
from django.contrib import messages
from django.utils.html import format_html
from .models import DomiciliazioniSubmission, DomiciliazioniDocument
from .views import send_domiciliazione_notification


logger = logging.getLogger(__name__)


# Per ogni esito, (email al collega, email allo studio), come dirlo allo studio
RESEND_MESSAGES = {
    (True, True): (messages.SUCCESS, "✓ Email inviate a collega e studio per {count} domiciliazione/i."),
    (False, True): (messages.WARNING, "Email inviata solo allo studio, il collega non l'ha ricevuta: {names}."),
    (True, False): (messages.WARNING, "Email inviata solo al collega, lo studio non l'ha ricevuta: {names}."),
    (False, False): (messages.ERROR, "✗ Nessuna email inviata, riprova più tardi: {names}."),
}


def resend_domiciliazione_email(modeladmin, request, queryset):
    """Azione admin per re-inviare le email di conferma domiciliazione."""
    outcomes = {}
    for submission in queryset:
        try:
            result = send_domiciliazione_notification(submission)
            outcome = (result['client'], result['studio'])
        except Exception as e:
            logger.error(f"Email non reinviate per la domiciliazione n. {submission.pk}: {type(e).__name__}")
            outcome = (False, False)
        outcomes.setdefault(outcome, []).append(
            f"{submission.nome_avvocato}, R.G. {submission.numero_rg or 'non indicato'}")

    for outcome, names in outcomes.items():
        level, text = RESEND_MESSAGES[outcome]
        # format_html come per le prenotazioni: i nomi li scrive il collega
        messages.add_message(request, level, format_html(text, count=len(names), names='; '.join(names)))

resend_domiciliazione_email.short_description = "📧 Reinvia email di conferma"
resend_domiciliazione_email.allowed_permissions = ('change',)


class DomiciliazioniDocumentInline(admin.TabularInline):
    model = DomiciliazioniDocument
    extra = 0
    readonly_fields = ['original_filename', 'uploaded_at']


@admin.register(DomiciliazioniSubmission)
class DomiciliazioniSubmissionAdmin(admin.ModelAdmin):
    list_display = ['numero_rg', 'tribunale', 'nome_avvocato', 'data_udienza', 'ora_udienza', 'allegati_count', 'status', 'submit_time']
    list_filter = ['status', 'tribunale', 'tipo_udienza', 'data_udienza']
    search_fields = ['nome_avvocato', 'email', 'numero_rg', 'parti_causa']
    readonly_fields = ['submit_time', 'allegati_count']
    ordering = ['-submit_time']
    inlines = [DomiciliazioniDocumentInline]
    actions = [resend_domiciliazione_email]
    
    @admin.display(description='📎 Allegati')
    def allegati_count(self, obj):
        count = obj.documents.count()
        if count == 0:
            return '—'
        return f'✓ {count}'
    
    fieldsets = (
        ('Avvocato Richiedente', {
            'fields': ('nome_avvocato', 'email', 'telefono', 'ordine_appartenenza')
        }),
        ('Tribunale', {
            'fields': ('tribunale', 'sezione', 'giudice', 'tipo_udienza')
        }),
        ('Causa', {
            'fields': ('numero_rg', 'parti_causa', 'data_udienza', 'ora_udienza')
        }),
        ('Attività', {
            'fields': ('attivita_richieste', 'note')
        }),
        ('Stato', {
            'fields': ('status', 'esito_udienza', 'submit_time')
        }),
    )
