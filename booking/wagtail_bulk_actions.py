"""
Bulk actions personalizzate per gli snippet Wagtail.

Questo modulo contiene le azioni bulk disponibili nella lista degli snippet,
permettendo operazioni su più elementi selezionati.
"""

from django.utils.translation import gettext_lazy as _
from wagtail.snippets.bulk_actions.snippet_bulk_action import SnippetBulkAction
from wagtail import hooks

from .models import Appointment
from .admin import resend_confirmation_email


@hooks.register('register_bulk_action')
class ResendEmailBulkAction(SnippetBulkAction):
    """Azione bulk per reinviare le email di conferma agli appuntamenti selezionati."""
    
    display_name = _("📧 Reinvia email")
    aria_label = _("Reinvia email di conferma per gli appuntamenti selezionati")
    action_type = "resend_email"
    template_name = "booking/bulk_actions/confirm_resend_email.html"
    models = [Appointment]

    def check_perm(self, appointment):
        """Senza, chiunque entri nel pannello legge nomi ed email dei clienti e spedisce."""
        return self.request.user.has_perm('booking.change_appointment')

    def get_execution_context(self):
        return {'request': self.request}

    @classmethod
    def execute_action(cls, objects, request, **kwargs):
        """Invia e mostra i messaggi con l'esito: Wagtail non ne aggiunge altri."""
        resend_confirmation_email(None, request, objects)
        return len(objects), 0
