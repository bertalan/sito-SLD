from django.core import signing
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.html import format_html
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import urlencode
from modelcluster.fields import ParentalKey
from modelcluster.models import ClusterableModel
from wagtail.admin.panels import FieldPanel, InlinePanel, HelpPanel, MultiFieldPanel
from wagtail.snippets.models import register_snippet
from sld_project.private_files import PrivateFileField
from sld_project.validators import validate_attachment_file
from .forms import AppointmentForm


class GoogleCalendarEvent(models.Model):
    """
    Cache locale degli eventi Google Calendar con prefisso "App ".
    Sincronizzato on-demand quando un visitatore accede alla pagina prenotazioni.
    """
    google_uid = models.CharField("UID Google", max_length=255, unique=True, db_index=True)
    summary = models.CharField("Titolo", max_length=255)
    start_datetime = models.DateTimeField("Inizio")
    end_datetime = models.DateTimeField("Fine")
    synced_at = models.DateTimeField("Ultima sincronizzazione")
    
    class Meta:
        verbose_name = "Evento Google Calendar"
        verbose_name_plural = "Eventi Google Calendar"
        ordering = ['start_datetime']
    
    def __str__(self):
        return f"{self.summary} - {self.start_datetime.strftime('%d/%m/%Y %H:%M')}"
    
    @property
    def duration_minutes(self):
        """Durata in minuti."""
        delta = self.end_datetime - self.start_datetime
        return int(delta.total_seconds() / 60)


class AvailabilityRule(models.Model):
    """Regola di disponibilità ricorsiva per appuntamenti."""
    
    WEEKDAYS = [
        (0, 'Lunedì'),
        (1, 'Martedì'),
        (2, 'Mercoledì'),
        (3, 'Giovedì'),
        (4, 'Venerdì'),
        (5, 'Sabato'),
        (6, 'Domenica'),
    ]
    
    name = models.CharField("Nome regola", max_length=100)
    weekday = models.IntegerField("Giorno della settimana", choices=WEEKDAYS)
    start_time = models.TimeField("Ora inizio")
    end_time = models.TimeField("Ora fine")
    is_active = models.BooleanField("Attiva", default=True)
    
    panels = [
        FieldPanel('name'),
        FieldPanel('weekday'),
        FieldPanel('start_time'),
        FieldPanel('end_time'),
        FieldPanel('is_active'),
    ]
    
    class Meta:
        verbose_name = "Regola di disponibilità"
        verbose_name_plural = "Regole di disponibilità"
        ordering = ['weekday', 'start_time']
    
    def __str__(self):
        return f"{self.name} - {self.get_weekday_display()} ({self.start_time}-{self.end_time})"


@register_snippet
class BlockedDate(models.Model):
    """Date bloccate (ferie, festivi, etc.)."""
    
    date = models.DateField("Data")
    reason = models.CharField("Motivo", max_length=200, blank=True)
    
    panels = [
        FieldPanel('date'),
        FieldPanel('reason'),
    ]
    
    class Meta:
        verbose_name = "Data bloccata"
        verbose_name_plural = "Date bloccate"
        ordering = ['date']
    
    def __str__(self):
        return f"{self.date} - {self.reason}"


# Stati che occupano lo slot, per la disponibilità e per il vincolo del database
SLOT_STATUSES = ('pending', 'confirmed', 'completed')

# Dopo questo tempo una prenotazione lasciata a metà dal cliente libera lo slot
PENDING_TIMEOUT = timedelta(minutes=30)

INVOICE_FIELDS = (
    'invoice_name', 'invoice_address', 'invoice_zip', 'invoice_city', 'invoice_province',
    'invoice_country', 'invoice_vat', 'invoice_sdi', 'invoice_pec',
)

# Un link di pagamento vale tanto, e mai oltre l'inizio dell'appuntamento
PAYMENT_LINK_MAX_AGE = timedelta(days=7)

SLOT_TAKEN_MESSAGE = "Questo orario è già occupato da un'altra prenotazione."


def _payment_link_signer():
    return signing.TimestampSigner(salt='booking.payment_link')


class Appointment(ClusterableModel):
    """Prenotazione appuntamento."""
    
    STATUS_CHOICES = [
        ('lead', 'Da ricontattare'),
        ('pending', 'In attesa di pagamento'),
        ('confirmed', 'Confermato'),
        ('cancelled', 'Annullato'),
        ('completed', 'Completato'),
    ]
    
    PAYMENT_METHOD_CHOICES = [
        ('paypal', 'PayPal'),
        ('stripe', 'Carta di credito (Stripe)'),
    ]
    
    CONSULTATION_TYPE_CHOICES = [
        ('in_person', 'In presenza'),
        ('video', 'Videochiamata'),
    ]
    
    # Dati cliente
    first_name = models.CharField("Nome", max_length=100)
    last_name = models.CharField("Cognome", max_length=100)
    email = models.EmailField("Email")
    phone = models.CharField("Telefono", max_length=20)
    notes = models.TextField("Note")
    
    # Tipo consulenza
    consultation_type = models.CharField("Tipo consulenza", max_length=20, choices=CONSULTATION_TYPE_CHOICES, default='in_person')
    videocall_code = models.CharField("Codice videochiamata", max_length=32, blank=True)
    
    # Data/ora appuntamento
    date = models.DateField("Data")
    time = models.TimeField("Ora")
    slot_count = models.PositiveIntegerField(
        "Numero slot", 
        default=1, 
        help_text="Numero di slot consecutivi da 30 minuti. Prezzo: €60 × numero slot."
    )
    
    # Stato e pagamento
    status = models.CharField("Stato", max_length=20, choices=STATUS_CHOICES, default='pending')
    payment_method = models.CharField("Metodo pagamento", max_length=20, choices=PAYMENT_METHOD_CHOICES, default='paypal')
    stripe_payment_intent_id = models.CharField(max_length=255, blank=True)
    paypal_payment_id = models.CharField(max_length=255, blank=True)
    amount_paid = models.DecimalField("Importo pagato", max_digits=10, decimal_places=2, default=0)
    
    # Rimborso
    refund_id = models.CharField("ID Rimborso", max_length=255, blank=True)
    refunded_at = models.DateTimeField("Data rimborso", null=True, blank=True)
    
    # Token per link pagamento
    payment_token = models.CharField("Token pagamento", max_length=64, blank=True)
    
    # Dati fatturazione (opzionali)
    invoice_name = models.CharField("Intestatario", max_length=200, blank=True, null=True)
    invoice_address = models.CharField("Indirizzo", max_length=300, blank=True, null=True)
    invoice_zip = models.CharField("CAP", max_length=10, blank=True, null=True)
    invoice_city = models.CharField("Città", max_length=100, blank=True, null=True)
    invoice_province = models.CharField("Provincia", max_length=2, blank=True, null=True)
    invoice_country = models.CharField("Nazione", max_length=100, default="Italia")
    invoice_vat = models.CharField("P.IVA / Codice Fiscale", max_length=20, blank=True, null=True)
    invoice_sdi = models.CharField("Codice SDI", max_length=7, blank=True, null=True)
    invoice_pec = models.EmailField("PEC", blank=True, null=True)
    
    # Vale anche per gli incassi da verificare: il testo che legge lo studio è nel pannello
    studio_notified_at = models.DateTimeField(
        "Avviso allo studio inviato il", null=True, blank=True, editable=False,
        help_text="Solo per le richieste da ricontattare")
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    base_form_class = AppointmentForm
    panels = [
        MultiFieldPanel([
            FieldPanel('first_name'),
            FieldPanel('last_name'),
            FieldPanel('email'),
            FieldPanel('phone'),
        ], heading="Dati Cliente"),
        MultiFieldPanel([
            FieldPanel('date'),
            FieldPanel('time'),
            FieldPanel('slot_count'),
            FieldPanel('consultation_type'),
            FieldPanel('notes'),
        ], heading="Appuntamento"),
        MultiFieldPanel([
            FieldPanel('status'),
            FieldPanel('payment_method'),
            FieldPanel('amount_paid'),
            FieldPanel('studio_notified_at', read_only=True,
                       help_text="Per le richieste da ricontattare e per gli incassi da verificare"),
            HelpPanel(content="""
                <div style="background: #e8f5e9; border-left: 4px solid #4caf50; padding: 12px 16px; margin-top: 12px; border-radius: 4px;">
                    <strong style="color: #2e7d32;">💰 Calcolo Prezzo:</strong>
                    <p style="margin: 8px 0 0 0;">Il prezzo totale dipende dal <strong>Numero slot</strong> (nella sezione Appuntamento): €60 × slot.</p>
                </div>
                <div style="background: #f0f4f8; border-left: 4px solid #007d7e; padding: 12px 16px; margin-top: 12px; border-radius: 4px;">
                    <strong style="color: #007d7e;">💡 Azioni disponibili nel menu "Salva":</strong>
                    <ul style="margin: 8px 0 0 0; padding-left: 20px; line-height: 1.8;">
                        <li><strong>📧 Invia Link Pagamento</strong> — Appare quando lo stato è <em>"In attesa di pagamento"</em> o <em>"Da ricontattare"</em>. Invia un'email al cliente con il link per pagare online e gli riserva l'orario.</li>
                        <li><strong>💰 Rimborsa Pagamento</strong> — Appare quando lo stato è <em>"Annullato"</em> e c'è un importo pagato non ancora rimborsato.</li>
                    </ul>
                    <p style="margin: 8px 0 0 0;"><strong>Da ricontattare</strong>: il cliente ha inviato la richiesta ma il pagamento online non è partito. Non ha pagato e l'orario è ancora libero. Dopo averlo sentito scegli <em>"Confermato"</em>, oppure annulla; il link serve solo quando il pagamento online funziona. Se manca la data dell'avviso, l'email allo studio non è partita: il sito riprova alla prossima richiesta.</p>
                </div>
            """),
        ], heading="Stato e Pagamento"),
        MultiFieldPanel([
            FieldPanel('invoice_name'),
            FieldPanel('invoice_address'),
            FieldPanel('invoice_zip'),
            FieldPanel('invoice_city'),
            FieldPanel('invoice_province'),
            FieldPanel('invoice_country'),
            FieldPanel('invoice_vat'),
            FieldPanel('invoice_sdi'),
            FieldPanel('invoice_pec'),
        ], heading="Dati Fatturazione", classname="collapsible collapsed"),
        InlinePanel('attachments', label="📎 Documenti allegati", heading="Documenti allegati"),
    ]
    
    class Meta:
        verbose_name = "Appuntamento"
        verbose_name_plural = "Appuntamenti"
        ordering = ['-date', '-time']
        constraints = [
            models.UniqueConstraint(
                fields=['date', 'time'],
                condition=models.Q(status__in=SLOT_STATUSES),
                name='booking_one_appointment_per_slot',
                violation_error_message=SLOT_TAKEN_MESSAGE,
            ),
        ]
    
    def __str__(self):
        return f"{self.first_name} {self.last_name} - {self.date} {self.time}"
    
    def clean(self):
        """Il vincolo confronta solo l'ora di inizio: qui gli appuntamenti che si sovrappongono."""
        super().clean()
        if self.status not in SLOT_STATUSES or not (self.date and self.time and self.slot_count):
            return
        others = Appointment.objects.filter(
            date=self.date, status__in=SLOT_STATUSES).exclude(pk=self.pk).exclude(time=self.time)
        if any(self.slot_times & other.slot_times for other in others):
            raise ValidationError(SLOT_TAKEN_MESSAGE)
    
    @property
    def has_invoice_data(self):
        """True se il cliente ha compilato i dati di fatturazione: la nazione ha già un valore."""
        return any(getattr(self, name) for name in INVOICE_FIELDS if name != 'invoice_country')
    
    @property
    def invoice_details(self):
        """Dati di fatturazione compilati, come coppie (etichetta, valore)."""
        return [(self._meta.get_field(name).verbose_name, getattr(self, name))
                for name in INVOICE_FIELDS if getattr(self, name)]
    
    def save(self, *args, **kwargs):
        # Genera codice videochiamata se è una consulenza video e non esiste già
        if self.consultation_type == 'video' and not self.videocall_code:
            import hashlib
            import secrets
            # Codice anonimo: hash di ID + segreto random
            secret = secrets.token_hex(8)
            raw = f"sld-{self.pk or secrets.token_hex(4)}-{secret}"
            self.videocall_code = hashlib.sha256(raw.encode()).hexdigest()[:16]
        super().save(*args, **kwargs)
    
    @property
    def jitsi_url(self):
        """Restituisce l'URL Jitsi per la videochiamata."""
        if self.consultation_type == 'video' and self.videocall_code:
            # Prova a recuperare il prefisso da SiteSettings
            prefix = "StudioLegale"
            try:
                from wagtail.models import Site
                from sld_project.models import SiteSettings
                site = Site.objects.filter(is_default_site=True).first()
                if site:
                    site_settings = SiteSettings.for_site(site)
                    if site_settings and site_settings.jitsi_room_prefix:
                        prefix = site_settings.jitsi_room_prefix
            except Exception:
                pass
            return f"https://meet.jit.si/{prefix}-{self.videocall_code}"
        return None
    
    @property
    def duration_minutes(self):
        """Durata totale in minuti."""
        from django.conf import settings
        slot_duration = getattr(settings, 'BOOKING_SLOT_DURATION', 30)
        return self.slot_count * slot_duration
    
    @property
    def slot_times(self):
        """Ore di inizio di tutti gli slot consecutivi dell'appuntamento."""
        from django.conf import settings
        slot_duration = getattr(settings, 'BOOKING_SLOT_DURATION', 30)
        start = datetime.combine(self.date, self.time)
        return {(start + timedelta(minutes=slot_duration * i)).time() for i in range(self.slot_count)}
    
    @property
    def starts_at(self):
        """Data e ora di inizio."""
        return timezone.make_aware(datetime.combine(self.date, self.time))
    
    @property
    def end_time(self):
        """Orario di fine appuntamento."""
        start_dt = datetime.combine(self.date, self.time)
        end_dt = start_dt + timedelta(minutes=self.duration_minutes)
        return end_dt.time()
    
    @property
    def total_price_cents(self):
        """Prezzo totale in centesimi."""
        from sld_project.models import SiteSettings
        return self.slot_count * SiteSettings.get_current().booking_price_cents
    
    @property
    def total_price(self):
        """Prezzo totale in euro."""
        return Decimal(self.total_price_cents) / 100
    
    @property
    def total_price_display(self):
        """Prezzo totale formattato per la visualizzazione (es: 60,00)."""
        return f"{self.total_price_cents / 100:.2f}".replace('.', ',')
    
    @property
    def can_refund(self):
        """Verifica se l'appuntamento può essere rimborsato."""
        return (
            self.status == 'cancelled' and 
            self.amount_paid > 0 and 
            not self.refund_id  # Non già rimborsato
        )
    
    @property
    def can_send_payment_link(self):
        """Verifica se si può inviare il link di pagamento."""
        # Un importo su una prenotazione in attesa è un incasso da verificare a mano
        return self.status in ('pending', 'lead') and self.amount_paid == 0
    
    @property
    def can_be_paid(self):
        """Verifica se il cliente può pagare dal link."""
        return self.status == 'pending' and self.amount_paid == 0
    
    def keep_for_the_studio(self):
        """
        Una prenotazione in attesa salvata dallo studio non scade come quelle
        abbandonate dai clienti: il link di pagamento è il segno che lo studio la tiene.
        """
        if self.can_be_paid:
            self.get_payment_link_url()

    def get_payment_link_url(self, request=None):
        """
        Genera l'URL per il pagamento diretto. Il token è firmato con la data di oggi:
        ogni link ha la sua scadenza, payment_link_expiry.
        """
        import secrets
        from django.urls import reverse
        
        # Genera token se non esiste
        if not self.payment_token:
            self.payment_token = secrets.token_urlsafe(32)
            self.save(update_fields=['payment_token'])
        
        path = reverse('booking:payment_link', kwargs={'appointment_id': self.id})
        url = f"{path}?{urlencode({'token': _payment_link_signer().sign(self.payment_token)})}"
        
        if request:
            return request.build_absolute_uri(url)
        return url
    
    @property
    def payment_link_expiry(self):
        """Fino a quando vale un link generato adesso."""
        return min(timezone.now() + PAYMENT_LINK_MAX_AGE, self.starts_at)
    
    def payment_link_state(self, token):
        """'valid', 'expired', oppure 'wrong' se il token non è di questa prenotazione."""
        token = token or ''
        expired = timezone.now() >= self.starts_at
        try:
            value = _payment_link_signer().unsign(token, max_age=PAYMENT_LINK_MAX_AGE)
        except signing.SignatureExpired:
            value, expired = _payment_link_signer().unsign(token), True
        except signing.BadSignature:
            # I link inviati quando non c'era una scadenza hanno il solo payment_token
            value, expired = token, True
        if not self.payment_token or not constant_time_compare(value, self.payment_token):
            return 'wrong'
        return 'expired' if expired else 'valid'
    
    def reserve_slot(self):
        """
        Da lead a prenotazione in attesa di pagamento, che occupa lo slot.
        ValidationError se intanto lo slot è stato preso.
        """
        self.status = 'pending'
        with transaction.atomic():
            self.lock_slots(self.date)
            self.delete_abandoned()
            self.clean()
            self.validate_constraints()
            self.save(update_fields=['status', 'updated_at'])
    
    @classmethod
    def abandoned(cls):
        """
        Prenotazioni lasciate a metà dal cliente: non occupano più lo slot e si cancellano.
        
        updated_at si rinnova quando parte un incasso. Restano fuori quelle con un
        incasso da verificare e quelle con un link di pagamento (payment_token): anche
        a link scaduto lo slot resta riservato finché lo studio non annulla.
        """
        return cls.objects.filter(
            status='pending', amount_paid=0, payment_token='',
            updated_at__lt=timezone.now() - PENDING_TIMEOUT)
    
    @classmethod
    def delete_abandoned(cls):
        """
        Cancella le prenotazioni abbandonate. Va chiamato in una transazione: il blocco
        di riga aspetta un incasso che parte adesso, che rinnova updated_at.
        """
        for appointment in list(cls.abandoned().select_for_update().order_by('pk')):
            appointment.delete()
    
    @staticmethod
    def lock_slots(date):
        """
        Mette in fila, fino a fine transazione, chi prende uno slot in quel giorno.
        
        Serve per gli appuntamenti di più slot, che il vincolo del database non
        confronta. Si blocca la regola di disponibilità: senza una regola non si prenota.
        """
        list(AvailabilityRule.objects.select_for_update().filter(
            weekday=date.weekday()).order_by('pk').values_list('pk'))
    
    @classmethod
    def get_available_slots(cls, date):
        """Restituisce gli slot disponibili per una data."""
        from django.conf import settings
        
        # Blocca solo domenica (6)
        weekday = date.weekday()
        if weekday == 6:
            return []
        
        if BlockedDate.objects.filter(date=date).exists():
            return []
        
        rules = AvailabilityRule.objects.filter(weekday=weekday, is_active=True)
        
        if not rules.exists():
            return []
        
        # Ottieni slot bloccati da Google Calendar
        from .google_calendar import get_blocked_slots_from_google
        google_blocked_slots = get_blocked_slots_from_google(date)
        
        # Ottieni tutti gli slot occupati dagli appuntamenti (inclusi multi-slot)
        booked_slots = set()
        appointments = cls.objects.filter(date=date, status__in=SLOT_STATUSES)
        for apt in appointments.exclude(pk__in=cls.abandoned()):
            booked_slots |= apt.slot_times
        
        slot_duration = getattr(settings, 'BOOKING_SLOT_DURATION', 30)
        slots = []
        
        for rule in rules:
            current_time = datetime.combine(date, rule.start_time)
            end_time = datetime.combine(date, rule.end_time)
            
            while current_time + timedelta(minutes=slot_duration) <= end_time:
                time_slot = current_time.time()
                # Escludi slot già prenotati nel DB
                is_booked = time_slot in booked_slots
                # Escludi slot bloccati da Google Calendar
                is_google_blocked = time_slot in google_blocked_slots
                
                if not is_booked and not is_google_blocked:
                    slots.append(time_slot)
                current_time += timedelta(minutes=slot_duration)
        
        return sorted(set(slots))


def appointment_attachment_path(instance, filename):
    """Genera il path per gli allegati degli appuntamenti."""
    return f'appointments/{instance.appointment.id}/{filename}'


class AppointmentAttachment(models.Model):
    """Allegato per un appuntamento."""
    
    appointment = ParentalKey(
        Appointment, 
        on_delete=models.CASCADE, 
        related_name='attachments',
        verbose_name="Appuntamento"
    )
    file = PrivateFileField(
        "File", 
        upload_to=appointment_attachment_path,
        validators=[validate_attachment_file]
    )
    original_filename = models.CharField("Nome file originale", max_length=255)
    uploaded_at = models.DateTimeField("Caricato il", auto_now_add=True)
    
    panels = [
        FieldPanel('file'),
        FieldPanel('original_filename', read_only=True),
    ]
    
    class Meta:
        verbose_name = "Allegato"
        verbose_name_plural = "Allegati"
    
    def __str__(self):
        if self.file:
            return format_html('<a href="{}" target="_blank">📥 {}</a>', self.file.url, self.original_filename)
        return self.original_filename
