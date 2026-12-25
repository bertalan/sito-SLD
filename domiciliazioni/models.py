from django.db import models
from django.utils.html import format_html
from modelcluster.fields import ParentalKey
from modelcluster.models import ClusterableModel
from wagtail.models import Page
from wagtail.fields import RichTextField
from wagtail.admin.panels import FieldPanel, InlinePanel, MultiFieldPanel
from wagtail.contrib.forms.models import AbstractEmailForm, AbstractFormField
from wagtail.snippets.models import register_snippet
from sld_project.private_files import PrivateFileField
from sld_project.validators import validate_document_file


class DomiciliazioniFormField(AbstractFormField):
    """Campo form per domiciliazioni."""
    page = ParentalKey('DomiciliazioniPage', on_delete=models.CASCADE, related_name='form_fields')


class DomiciliazioniPage(AbstractEmailForm):
    """Pagina domiciliazioni con form e upload documenti."""
    
    intro = RichTextField("Introduzione", blank=True)
    service_description = RichTextField("Descrizione servizio", blank=True)
    thank_you_text = RichTextField("Testo ringraziamento", blank=True)
    tribunali = models.TextField("Tribunali coperti", blank=True, help_text="Uno per riga")
    
    content_panels = AbstractEmailForm.content_panels + [
        FieldPanel('intro'),
        FieldPanel('service_description'),
        FieldPanel('tribunali'),
        InlinePanel('form_fields', label="Campi del form"),
        FieldPanel('thank_you_text'),
        MultiFieldPanel([
            FieldPanel('to_address'),
            FieldPanel('from_address'),
            FieldPanel('subject'),
        ], heading="Email"),
    ]
    
    class Meta:
        verbose_name = "Pagina Domiciliazioni"
    
    def get_tribunali_list(self):
        if self.tribunali:
            return [t.strip() for t in self.tribunali.split('\n') if t.strip()]
        return []
    
    def serve(self, request):
        from django.shortcuts import render, redirect
        from django.http import HttpResponse
        from django_ratelimit.core import is_ratelimited
        from .views import process_domiciliazione_form
        from sld_project.ratelimit import RATE_LIMITS
        
        problem = None
        if request.method == 'POST':
            # Rate limiting per protezione spam (5 richieste/minuto per IP)
            if is_ratelimited(
                request=request,
                group='domiciliazioni',
                key='ip',
                rate=RATE_LIMITS['domiciliazioni'],
                increment=True
            ):
                return HttpResponse(
                    '<html><body><h1>Troppe richieste</h1>'
                    '<p>Hai inviato troppe richieste. Riprova tra qualche minuto.</p>'
                    '</body></html>',
                    status=429,
                    content_type='text/html'
                )
            
            submission, problem = process_domiciliazione_form(request, self)
            if submission:
                # Mostra pagina di ringraziamento
                return render(request, 'domiciliazioni/domiciliazioni_landing.html', {
                    'page': self,
                    'submission': submission,
                    'tribunale_choices': get_tribunale_choices(),
                    'tipo_udienza_choices': get_tipo_udienza_choices(),
                })
        
        # GET, oppure richiesta non registrata: mostra il form
        return render(request, 'domiciliazioni/domiciliazioni_page.html', {
            'page': self,
            'self': self,
            'problem': problem,
            'office_without_hearing': OFFICE_WITHOUT_HEARING,
            'tribunale_choices': get_tribunale_choices(),
            'tipo_udienza_choices': get_tipo_udienza_choices(),
        })


# Scelte per tipo udienza/servizio - Fallback se SiteSettings non disponibile
TIPO_UDIENZA_CHOICES_DEFAULT = [
    ('civile', 'Udienza Civile'),
    ('penale', 'Udienza Penale'),
    ('lavoro', 'Udienza Lavoro'),
    ('famiglia', 'Udienza Famiglia'),
    ('esecuzioni', 'Esecuzioni'),
    ('fallimentare', 'Fallimentare'),
    ('volontaria', 'Volontaria Giurisdizione'),
    ('notificazioni', 'Ufficio notificazioni'),
    ('esecuzione_protesti', 'Ufficio esecuzione e protesti'),
    ('altro', 'Altro'),
]

# Scelte per tribunale/ufficio - Fallback se SiteSettings non disponibile
TRIBUNALE_CHOICES_DEFAULT = [
    ('roma', 'Tribunale di Roma'),
    ('corte_appello', "Corte d'Appello di Roma"),
    ('gdp', 'Giudice di Pace di Roma'),
    ('tar', 'TAR Lazio'),
    ('unep', 'Ufficio UNEP di Roma'),
]


# L'unica voce che non riguarda una causa: numero R.G. e data dell'udienza possono mancare
OFFICE_WITHOUT_HEARING = 'unep'


def get_tribunale_choices():
    """Ottiene le choices per tribunali da SiteSettings o usa il default."""
    try:
        from sld_project.models import SiteSettings
        settings = SiteSettings.get_current()
        if settings.pk:
            choices = settings.get_tribunali_choices()
            if choices:
                return choices
    except Exception:
        pass
    return TRIBUNALE_CHOICES_DEFAULT


def get_tipo_udienza_choices():
    """Ottiene le choices per tipi udienza da SiteSettings o usa il default."""
    try:
        from sld_project.models import SiteSettings
        settings = SiteSettings.get_current()
        if settings.pk:
            choices = settings.get_tipi_udienza_choices()
            if choices:
                return choices
    except Exception:
        pass
    return TIPO_UDIENZA_CHOICES_DEFAULT


# Per compatibilità - usati ancora in alcuni punti
TIPO_UDIENZA_CHOICES = TIPO_UDIENZA_CHOICES_DEFAULT
TRIBUNALE_CHOICES = TRIBUNALE_CHOICES_DEFAULT


class DomiciliazioniSubmission(ClusterableModel):
    """Submission domiciliazione con allegati."""
    
    STATUS_CHOICES = [
        ('pending', 'In attesa'),
        ('accepted', 'Accettata'),
        ('completed', 'Completata'),
        ('cancelled', 'Annullata'),
    ]
    
    page = models.ForeignKey(DomiciliazioniPage, on_delete=models.CASCADE, related_name='submissions', null=True, blank=True)
    form_data = models.JSONField(default=dict, blank=True)
    submit_time = models.DateTimeField(auto_now_add=True)
    
    # Dati avvocato richiedente
    nome_avvocato = models.CharField("Nome e Cognome Avvocato", max_length=200)
    email = models.EmailField("Email")
    telefono = models.CharField("Telefono", max_length=30, blank=True)
    ordine_appartenenza = models.CharField("Ordine di appartenenza", max_length=100, blank=True)
    
    # Dati udienza
    tribunale = models.CharField("Tribunale", max_length=100)
    sezione = models.CharField("Sezione", max_length=50, blank=True, help_text="Es: Sezione Civile, Sezione Lavoro")
    giudice = models.CharField("Giudice", max_length=100, blank=True)
    tipo_udienza = models.CharField("Tipo udienza", max_length=100, default='civile')
    
    # Dati causa
    numero_rg = models.CharField("Numero R.G.", max_length=50, default='', help_text="Numero di Ruolo Generale (es: 1234/2025)")
    parti_causa = models.TextField("Parti in causa", blank=True, help_text="Attore vs Convenuto")
    
    # Data e ora udienza
    data_udienza = models.DateField("Data udienza", null=True, blank=True)
    ora_udienza = models.TimeField("Ora udienza", null=True, blank=True)
    
    # Attività richieste
    attivita_richieste = models.TextField("Attività richieste", blank=True, 
        help_text="Descrivi le attività da svolgere in udienza (es: mera comparizione, deposito atti, richiesta rinvio)")
    
    # Note e istruzioni
    note = models.TextField("Note e istruzioni", blank=True)
    
    # Stato
    status = models.CharField("Stato", max_length=20, choices=STATUS_CHOICES, default='pending')
    esito_udienza = models.TextField("Esito udienza", blank=True)
    studio_notified_at = models.DateTimeField(
        "Avviso allo studio inviato il", null=True, blank=True, editable=False)
    
    panels = [
        MultiFieldPanel([
            FieldPanel('nome_avvocato'),
            FieldPanel('email'),
            FieldPanel('telefono'),
            FieldPanel('ordine_appartenenza'),
        ], heading="Dati Avvocato"),
        MultiFieldPanel([
            FieldPanel('tribunale'),
            FieldPanel('sezione'),
            FieldPanel('giudice'),
            FieldPanel('tipo_udienza'),
        ], heading="Tribunale"),
        MultiFieldPanel([
            FieldPanel('numero_rg'),
            FieldPanel('parti_causa'),
            FieldPanel('data_udienza'),
            FieldPanel('ora_udienza'),
        ], heading="Dati Causa"),
        MultiFieldPanel([
            FieldPanel('attivita_richieste'),
            FieldPanel('note'),
        ], heading="Attività"),
        MultiFieldPanel([
            FieldPanel('status'),
            FieldPanel('esito_udienza'),
            FieldPanel('studio_notified_at', read_only=True),
        ], heading="Stato"),
        InlinePanel('documents', label="📎 Documenti allegati", heading="Documenti allegati"),
    ]
    
    class Meta:
        verbose_name = "Richiesta domiciliazione"
        verbose_name_plural = "Richieste domiciliazione"
        ordering = ['-submit_time']
    
    def __str__(self):
        return f"{self.tribunale} - {self.data_udienza} - {self.numero_rg}"

    # Le scelte stanno in Impostazioni Studio, non nel campo: questi metodi Django non li crea
    def get_tribunale_display(self):
        return dict(get_tribunale_choices()).get(self.tribunale, self.tribunale)

    def get_tipo_udienza_display(self):
        return dict(get_tipo_udienza_choices()).get(self.tipo_udienza, self.tipo_udienza)


class DomiciliazioniDocument(models.Model):
    """Documento allegato."""
    
    submission = ParentalKey(DomiciliazioniSubmission, on_delete=models.CASCADE, related_name='documents')
    file = PrivateFileField(
        "Documento", 
        upload_to='domiciliazioni/%Y/%m/',
        validators=[validate_document_file]
    )
    original_filename = models.CharField("Nome file", max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    
    panels = [
        FieldPanel('file'),
        FieldPanel('original_filename', read_only=True),
    ]
    
    class Meta:
        verbose_name = "Documento allegato"
        verbose_name_plural = "Documenti allegati"
    
    def __str__(self):
        if self.file:
            return format_html('<a href="{}" target="_blank">📥 {}</a>', self.file.url, self.original_filename)
        return self.original_filename
