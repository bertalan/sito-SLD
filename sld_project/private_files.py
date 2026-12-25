"""
Allegati dei clienti: file fuori da MEDIA_ROOT, che nginx serve a chiunque,
scaricabili solo dall'admin e cancellati insieme alla loro riga nel database.
"""
import logging

from django.conf import settings
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage
from django.db import models, transaction
from django.db.models.fields.files import FieldFile
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views import View

logger = logging.getLogger(__name__)


class PrivateMediaStorage(FileSystemStorage):
    """File leggibili solo dall'utente del sito, senza un URL pubblico."""
    base_url = None


def private_storage():
    """Da passare come callable, così le migrazioni non contengono il percorso."""
    return PrivateMediaStorage(
        location=settings.PRIVATE_MEDIA_ROOT,
        file_permissions_mode=0o600,
        directory_permissions_mode=0o700,
    )


class PrivateFieldFile(FieldFile):

    @property
    def url(self):
        """Indirizzo della vista admin che scarica il file (PrivateFileView)."""
        self._require_file()
        if self.instance.pk is None:
            return ''
        meta = self.instance._meta
        return reverse(f'{meta.app_label}_{meta.model_name}_file', args=[self.instance.pk])


def remove_from_disk(file, label):
    """
    Cancella un file. Un errore va solo nei log: chi cancella una prenotazione non
    deve esserne fermato. Il nome del file, scelto dal cliente, non si scrive.
    """
    try:
        file.storage.delete(file.name)
    except Exception as e:
        logger.error(f"{label} non cancellato: {type(e).__name__}")


class PrivateFileField(models.FileField):
    """
    La cancellazione della riga porta con sé il file, da qualunque parte arrivi:
    admin, pulizie automatiche, cancellazione multipla o a cascata.
    """
    attr_class = PrivateFieldFile

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('storage', private_storage)
        super().__init__(*args, **kwargs)

    def contribute_to_class(self, cls, name, **kwargs):
        super().contribute_to_class(cls, name, **kwargs)
        if not cls._meta.abstract:
            models.signals.post_delete.connect(self._remove_file, sender=cls)

    def _remove_file(self, instance, using, **kwargs):
        file = getattr(instance, self.attname)
        if file:
            label = f"File di {instance._meta.label} n. {instance.pk}"
            # Solo a cancellazione confermata: il file non si recupera
            transaction.on_commit(lambda: remove_from_disk(file, label), using=using)


class PrivateFileView(View):
    """
    Scarica il file di un allegato. Va registrata con register_admin_urls, che
    richiede l'accesso all'admin; in più basta uno dei permessi indicati.
    """
    model = None
    permissions = ()

    def get(self, request, pk):
        if not any(request.user.has_perm(p) for p in self.permissions):
            raise PermissionDenied

        attachment = get_object_or_404(self.model, pk=pk)
        try:
            file = attachment.file.open('rb')
        except (FileNotFoundError, SuspiciousFileOperation, ValueError):
            raise Http404("File non trovato")

        response = FileResponse(file, as_attachment=True, filename=attachment.original_filename)
        response['X-Content-Type-Options'] = 'nosniff'
        return response
