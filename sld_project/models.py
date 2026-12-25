"""
Site-wide settings editable from Wagtail admin.
"""
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from wagtail.admin.panels import FieldPanel, MultiFieldPanel
from wagtail.contrib.settings.models import BaseSiteSetting, register_setting

from .colors import (
    MIN_CONTRAST,
    contrast,
    is_hex_color,
    lighten_for_dark,
    lighten_while_readable,
)


@register_setting(icon="cog")
class SiteSettings(BaseSiteSetting):
    """Impostazioni globali dello studio legale, editabili dall'admin."""
    
    class Meta:
        verbose_name = "Impostazioni Studio"
        verbose_name_plural = "Impostazioni Studio"
    
    # Info Studio
    studio_name = models.CharField(
        "Nome Studio", 
        max_length=200, 
        default="Studio Legale",
        help_text="Es: Studio Legale Rossi"
    )
    logo = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        verbose_name="Logo",
        help_text="Logo dello studio (SVG, PNG o JPG). Carica come immagine."
    )
    favicon = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        verbose_name="Favicon",
        help_text="Icona del sito (PNG 32x32 o SVG). Carica come immagine."
    )
    default_social_image = models.ForeignKey(
        'wagtailimages.Image',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        verbose_name="Immagine Social Default",
        help_text="Immagine 1200x630 px per condivisioni social (Facebook, Twitter, LinkedIn). Usata come fallback se la pagina non ha immagine."
    )
    lawyer_name = models.CharField(
        "Nome Avvocato", 
        max_length=200, 
        default="",
        help_text="Nome completo con titolo"
    )
    
    # Email: ogni campo fa una cosa sola. Gli avvisi senza un indirizzo proprio vanno ad alert_email
    email = models.EmailField(
        "Email visibile ai clienti",
        default="",
        blank=True,
        help_text="Compare sul sito, nella firma delle email e negli inviti di calendario: è qui che "
                  "scrivono i clienti. Non riceve gli avvisi del sito."
    )
    email_pec = models.EmailField(
        "PEC visibile ai clienti",
        default="",
        blank=True,
        help_text="Compare sul sito e nella firma delle email. Il sito non vi spedisce nulla."
    )
    alert_email = models.EmailField(
        "Email che riceve gli avvisi del sito",
        default="",
        help_text="Riceve prenotazioni e domiciliazioni, se qui sotto non indichi un indirizzo diverso. "
                  "I clienti non la vedono."
    )
    bookings_email = models.EmailField(
        "Email per le prenotazioni",
        default="",
        db_default="",
        blank=True,
        help_text="Facoltativa. Riceve le nuove prenotazioni, le richieste da ricontattare e i pagamenti da "
                  "verificare. Se è vuota, arrivano a «Email che riceve gli avvisi del sito»."
    )
    domiciliazioni_email = models.EmailField(
        "Email per le domiciliazioni",
        default="",
        db_default="",
        blank=True,
        help_text="Facoltativa. Riceve le richieste di domiciliazione. "
                  "Se è vuota, arrivano a «Email che riceve gli avvisi del sito»."
    )

    # Contatti
    phone = models.CharField(
        "Telefono", 
        max_length=30, 
        default="",
        blank=True,
        help_text="Formato internazionale: +39 06 1234567"
    )
    mobile_phone = models.CharField(
        "Cellulare", 
        max_length=30, 
        blank=True,
        help_text="Opzionale - visibile solo se compilato"
    )
    
    # Sede
    address = models.CharField(
        "Indirizzo", 
        max_length=300, 
        default="",
        blank=True,
        help_text="Indirizzo completo con CAP (es: Via Roma, 1 - 00100 Roma)"
    )
    city = models.CharField(
        "Città", 
        max_length=100, 
        default="",
        blank=True,
        help_text="Solo il nome della città (es: Roma, Milano, Bari)"
    )
    province = models.CharField(
        "Provincia/Regione",
        max_length=100,
        default="",
        help_text="Provincia o regione per SEO (es: Puglia, Lazio, Lombardia)"
    )
    cap = models.CharField(
        "CAP",
        max_length=10,
        default="",
        blank=True,
        help_text="Codice di Avviamento Postale (es: 73100)"
    )
    maps_url = models.URLField(
        "URL Mappa", 
        default="",
        blank=True,
        help_text="Copia il link 'Condividi' da Google Maps o Apple Maps"
    )
    maps_lat = models.CharField(
        "Latitudine", 
        max_length=20,
        default="",
        blank=True,
        help_text="Clicca destro su Google Maps → 'Cosa c'è qui?' per vedere le coordinate (es: 41.902782)"
    )
    maps_lng = models.CharField(
        "Longitudine", 
        max_length=20,
        default="",
        blank=True,
        help_text="Seconda coordinata dopo la virgola (es: 12.496366)"
    )
    
    # Web & Social
    website = models.CharField(
        "Sito Web", 
        max_length=200, 
        default="",
        blank=True,
        help_text="Senza https:// (es: www.studiolegalrossi.it)"
    )
    facebook_url = models.URLField(
        "Facebook", 
        blank=True,
        help_text="URL completo (es: https://facebook.com/studiolegalrossi)"
    )
    x_url = models.URLField(
        "X (ex Twitter)", 
        blank=True,
        help_text="URL completo (es: https://x.com/avvrossi)"
    )
    linkedin_url = models.URLField(
        "LinkedIn", 
        blank=True,
        help_text="URL completo (es: https://linkedin.com/in/mariorossi)"
    )
    
    # Jitsi
    jitsi_room_prefix = models.CharField(
        "Prefisso stanza Jitsi",
        max_length=50,
        default="StudioLegale",
        help_text="Solo lettere senza spazi. Il link finale sarà: meet.jit.si/Prefisso-[codice casuale a 16 caratteri]"
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # COLORI
    # I default di questi campi sono l'unico posto del codice con i colori del sito
    # ═══════════════════════════════════════════════════════════════════════════
    
    color_black = models.CharField(
        "Colore Nero",
        max_length=7,
        default="#0a0a0a",
        help_text="Colore nero principale per testi e sfondi scuri (formato HEX: #000000)"
    )
    color_dark = models.CharField(
        "Colore Scuro",
        max_length=7,
        default="#1a1a1a",
        help_text="Grigio scuro per elementi secondari (formato HEX: #000000)"
    )
    color_gray = models.CharField(
        "Colore Grigio",
        max_length=7,
        default="#525252",
        help_text="Grigio per testi secondari (formato HEX: #000000)"
    )
    color_silver = models.CharField(
        "Colore Argento",
        max_length=7,
        default="#f5f5f5",
        help_text="Sfondo chiaro per sezioni alternate (formato HEX: #000000)"
    )
    color_white = models.CharField(
        "Colore Bianco",
        max_length=7,
        default="#ffffff",
        help_text="Bianco per sfondi e testi chiari (formato HEX: #000000)"
    )
    color_accent = models.CharField(
        "Colore Accento",
        max_length=7,
        default="#cc0667",
        help_text="Magenta, lo stesso del logo: pulsanti, link e decorazioni (formato HEX: #000000)"
    )
    color_accent_hover = models.CharField(
        "Colore Accento Hover",
        max_length=7,
        default="#99054d",
        help_text="Colore accento al passaggio del mouse, tipicamente più scuro (formato HEX: #000000)"
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # DOMICILIAZIONI
    # ═══════════════════════════════════════════════════════════════════════════
    
    domiciliazioni_tribunali = models.TextField(
        "Tribunali / Uffici",
        blank=True,
        default="roma|Tribunale di Roma\ncorte_appello|Corte d'Appello di Roma\ngdp|Giudice di Pace di Roma\ntar|TAR Lazio\nunep|Ufficio UNEP di Roma",
        help_text="Una voce per riga. Formato: codice|Etichetta visibile. Es: roma|Tribunale di Roma. "
                  "Numero R.G. e data dell'udienza sono obbligatori per tutte le voci, tranne quella con codice unep"
    )
    domiciliazioni_tipi_udienza = models.TextField(
        "Tipi Udienza / Servizio",
        blank=True,
        default="civile|Udienza Civile\npenale|Udienza Penale\nlavoro|Udienza Lavoro\nfamiglia|Udienza Famiglia\nesecuzioni|Esecuzioni\nfallimentare|Fallimentare\nvolontaria|Volontaria Giurisdizione\nnotificazioni|Ufficio notificazioni\nesecuzione_protesti|Ufficio esecuzione e protesti\naltro|Altro",
        help_text="Una voce per riga. Formato: codice|Etichetta visibile. Es: civile|Udienza Civile"
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # PAGAMENTI
    # ═══════════════════════════════════════════════════════════════════════════
    # NOTA: Tutte le configurazioni pagamento sono in .env per sicurezza:
    # - PAYMENT_MODE (demo/sandbox/live)
    # - STRIPE_PUBLIC_KEY, STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET
    # - PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET, PAYPAL_MODE
    
    # Non mostrato nell'admin: vale BOOKING_SLOT_DURATION del .env, perché cambiarla
    # cambierebbe anche la durata degli appuntamenti già presi
    booking_slot_duration = models.PositiveIntegerField(
        "Durata slot (minuti)",
        default=30,
        help_text="Valori consigliati: 15, 30, 45 o 60 minuti"
    )
    booking_price_cents = models.PositiveIntegerField(
        "Prezzo consulenza (centesimi)",
        default=6000,
        validators=[MinValueValidator(1000, "Il prezzo va scritto in centesimi: per 60 € scrivi 6000.")],
        help_text="Prezzo della durata minima, in centesimi: 6000 = €60,00. Due durate costano il doppio. "
                  "Vale da subito, anche per le prenotazioni non ancora pagate"
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # EMAIL SMTP
    # Non più usati né mostrati nell'admin: la casella che spedisce si configura nel .env
    # ═══════════════════════════════════════════════════════════════════════════
    
    email_host = models.CharField(
        "Server SMTP",
        max_length=200,
        blank=True,
        help_text="ℹ️ Esempio: smtp.gmail.com, smtp.office365.com, smtp.tuoserver.it"
    )
    email_port = models.PositiveIntegerField(
        "Porta SMTP",
        default=587,
        help_text="ℹ️ Porte comuni: 587 (TLS), 465 (SSL), 25 (non criptata)"
    )
    email_use_tls = models.BooleanField(
        "Usa TLS",
        default=True,
        help_text="Attiva per connessione sicura (raccomandato)"
    )
    email_host_user = models.CharField(
        "Username SMTP",
        max_length=200,
        blank=True,
        help_text="ℹ️ Solitamente l'indirizzo email completo"
    )
    email_host_password = models.CharField(
        "Password SMTP",
        max_length=200,
        blank=True,
        help_text="ℹ️ Per Gmail con 2FA: usa 'Password per le app' da Sicurezza account"
    )
    email_from_address = models.CharField(
        "Email mittente",
        max_length=200,
        blank=True,
        help_text="ℹ️ Formato: 'Studio Legale <info@example.com>'"
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ANALYTICS
    # ═══════════════════════════════════════════════════════════════════════════
    
    ga4_measurement_id = models.CharField(
        "Google Analytics 4 ID",
        max_length=50,
        blank=True,
        help_text="ℹ️ Trova in: Google Analytics → Admin → Data Streams → Measurement ID (G-XXXXXXXXXX)"
    )
    matomo_url = models.URLField(
        "Matomo URL",
        blank=True,
        help_text="ℹ️ URL della tua installazione Matomo (es: https://matomo.example.com)"
    )
    matomo_site_id = models.CharField(
        "Matomo Site ID",
        max_length=10,
        blank=True,
        help_text="ℹ️ Trova in: Matomo → Impostazioni → Siti Web → ID del sito"
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # GOOGLE CALENDAR
    # ═══════════════════════════════════════════════════════════════════════════
    
    # NOTA: google_calendar_ical_url è stato spostato in .env per sicurezza
    # (contiene un token segreto). Vedi: GOOGLE_CALENDAR_ICAL_URL
    # Non mostrato nell'admin: vale GOOGLE_CALENDAR_CACHE_TTL del .env
    google_calendar_cache_ttl = models.PositiveIntegerField(
        "Cache Google Calendar (secondi)",
        default=600,
        help_text="Durata cache eventi calendario. Default: 600 = 10 minuti"
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # PAGINE LEGALI
    # ═══════════════════════════════════════════════════════════════════════════
    
    privacy_policy = models.TextField(
        "Privacy Policy",
        blank=True,
        help_text="Testo completo della Privacy Policy. Usa HTML per la formattazione. Le variabili {{studio_name}}, {{lawyer_name}}, {{address}}, {{city}}, {{email}}, {{email_pec}}, {{phone}} verranno sostituite automaticamente."
    )
    terms_conditions = models.TextField(
        "Termini e Condizioni",
        blank=True,
        help_text="Testo completo dei Termini e Condizioni. Usa HTML per la formattazione. Le variabili {{studio_name}}, {{lawyer_name}}, {{address}}, {{city}}, {{email}}, {{email_pec}}, {{phone}} verranno sostituite automaticamente."
    )
    
    panels = [
        MultiFieldPanel([
            FieldPanel('studio_name'),
            FieldPanel('logo'),
            FieldPanel('favicon'),
            FieldPanel('default_social_image'),
            FieldPanel('lawyer_name'),
        ], heading="Identità Studio"),
        MultiFieldPanel([
            FieldPanel('color_black'),
            FieldPanel('color_dark'),
            FieldPanel('color_gray'),
            FieldPanel('color_silver'),
            FieldPanel('color_white'),
            FieldPanel('color_accent'),
            FieldPanel('color_accent_hover'),
        ], heading="🎨 Colori", classname="collapsible collapsed", help_text=(
            "Valgono per tutto il sito e si cambiano solo qui. Un colore troppo chiaro "
            "per essere letto non viene accettato; le varianti per gli sfondi scuri "
            "si calcolano da sole."
        )),
        MultiFieldPanel([
            FieldPanel('email'),
            FieldPanel('email_pec'),
            FieldPanel('alert_email'),
            FieldPanel('bookings_email'),
            FieldPanel('domiciliazioni_email'),
        ], heading="📧 Email"),
        MultiFieldPanel([
            FieldPanel('phone'),
            FieldPanel('mobile_phone'),
        ], heading="Contatti"),
        MultiFieldPanel([
            FieldPanel('address'),
            FieldPanel('city'),
            FieldPanel('province'),
            FieldPanel('cap'),
            FieldPanel('maps_url'),
            FieldPanel('maps_lat'),
            FieldPanel('maps_lng'),
        ], heading="Sede"),
        MultiFieldPanel([
            FieldPanel('website'),
            FieldPanel('facebook_url'),
            FieldPanel('x_url'),
            FieldPanel('linkedin_url'),
        ], heading="Web & Social"),
        MultiFieldPanel([
            FieldPanel('jitsi_room_prefix'),
        ], heading="Videochiamate"),
        MultiFieldPanel([
            FieldPanel('domiciliazioni_tribunali'),
            FieldPanel('domiciliazioni_tipi_udienza'),
        ], heading="📋 Domiciliazioni", classname="collapsible"),
        MultiFieldPanel([
            FieldPanel('booking_price_cents'),
        ], heading="💳 Prenotazioni", classname="collapsible"),
        MultiFieldPanel([
            FieldPanel('ga4_measurement_id'),
            FieldPanel('matomo_url'),
            FieldPanel('matomo_site_id'),
        ], heading="📊 Analytics", classname="collapsible collapsed"),
        MultiFieldPanel([
            FieldPanel('privacy_policy'),
            FieldPanel('terms_conditions'),
        ], heading="📄 Pagine Legali", classname="collapsible collapsed"),
    ]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # PROPRIETÀ PER VERIFICARE STATO CONFIGURAZIONE SEGRETI (da .env)
    # ═══════════════════════════════════════════════════════════════════════════
    
    @property
    def stripe_secret_configured(self):
        """Ritorna True se STRIPE_SECRET_KEY è configurata in .env"""
        import os
        return bool(os.environ.get('STRIPE_SECRET_KEY', ''))
    
    @property
    def stripe_webhook_configured(self):
        """Ritorna True se STRIPE_WEBHOOK_SECRET è configurata in .env"""
        import os
        return bool(os.environ.get('STRIPE_WEBHOOK_SECRET', ''))
    
    @property
    def paypal_secret_configured(self):
        """Ritorna True se PAYPAL_CLIENT_SECRET è configurata in .env"""
        import os
        return bool(os.environ.get('PAYPAL_CLIENT_SECRET', ''))
    
    @property
    def google_calendar_configured(self):
        """Ritorna True se GOOGLE_CALENDAR_ICAL_URL è configurata in .env"""
        import os
        return bool(os.environ.get('GOOGLE_CALENDAR_ICAL_URL', ''))
    
    @classmethod
    def get_current(cls):
        """
        Helper per ottenere le impostazioni del sito corrente.
        Usare questo metodo nel codice Python (views, email_service, ecc.)
        """
        from wagtail.models import Site
        try:
            site = Site.objects.filter(is_default_site=True).first()
            if site:
                return cls.for_site(site)
        except Exception:
            pass
        # Ritorna un'istanza vuota con i default
        return cls()
    
    def save(self, *args, **kwargs):
        """Normalizza le coordinate prima del salvataggio."""
        # Converti virgola in punto per le coordinate
        if self.maps_lat:
            self.maps_lat = str(self.maps_lat).replace(',', '.').strip()
        if self.maps_lng:
            self.maps_lng = str(self.maps_lng).replace(',', '.').strip()
        super().save(*args, **kwargs)
    
    def get_maps_lat_float(self):
        """Ritorna la latitudine come float."""
        try:
            return float(str(self.maps_lat).replace(',', '.'))
        except (ValueError, TypeError):
            return 41.902782
    
    def get_maps_lng_float(self):
        """Ritorna la longitudine come float."""
        try:
            return float(str(self.maps_lng).replace(',', '.'))
        except (ValueError, TypeError):
            return 12.496366
    
    def get_contact_dict(self):
        """Ritorna un dizionario con i dati di contatto, tutti visibili ai clienti."""
        return {
            'studio_name': self.studio_name,
            'lawyer_name': self.lawyer_name,
            'email': self.email,
            'email_pec': self.email_pec,
            'phone': self.phone,
            'mobile_phone': self.mobile_phone,
            'address': self.address,
            'city': self.city,
            'maps_url': self.maps_url,
            'website': self.website,
        }

    COLOR_FIELDS = (
        'color_black', 'color_dark', 'color_gray', 'color_silver',
        'color_white', 'color_accent', 'color_accent_hover',
    )
    # Testo e sfondo che si incontrano davvero nelle pagine
    COLOR_PAIRS = (
        ('color_accent', 'color_white'),
        ('color_accent', 'color_silver'),
        ('color_accent_hover', 'color_white'),
        ('color_gray', 'color_white'),
        ('color_gray', 'color_silver'),
        ('color_black', 'color_silver'),
        ('color_white', 'color_black'),
        ('color_white', 'color_dark'),
    )

    def clean(self):
        super().clean()
        self._clean_colors()

    def _clean_colors(self):
        """
        Rifiuta i colori illeggibili, guardando solo quelli appena cambiati:
        chi ha già un colore fuori soglia deve poter salvare il resto.
        """
        saved = type(self).objects.filter(pk=self.pk).values(*self.COLOR_FIELDS).first() or {}
        changed = [
            field for field in self.COLOR_FIELDS
            if getattr(self, field).lower() != saved.get(field, '').lower()
        ]
        errors = {
            field: "Scrivi il colore in formato HEX: # e sei cifre, ad esempio #000000."
            for field in changed if not is_hex_color(getattr(self, field))
        }
        for text, background in self.COLOR_PAIRS:
            values = getattr(self, text), getattr(self, background)
            culprit = text if text in changed else background
            if culprit not in changed or culprit in errors or not all(map(is_hex_color, values)):
                continue
            ratio = contrast(*values)
            if ratio < MIN_CONTRAST:
                name, other = (self._meta.get_field(f).verbose_name for f in (text, background))
                errors[culprit] = (
                    f"{name} ({values[0]}) non si legge bene su {other} ({values[1]}): "
                    f"il contrasto è {self._format_ratio(ratio)}, serve almeno "
                    f"{self._format_ratio(MIN_CONTRAST)}."
                )
        if errors:
            raise ValidationError(errors)

    @staticmethod
    def _format_ratio(ratio):
        """Due decimali per difetto: 4,499 non deve diventare 4,5."""
        return f"{int(ratio * 100) / 100:g}".replace('.', ',')

    def get_brand_colors(self):
        """
        I colori del sito e le varianti ricavate, con i nomi delle classi CSS.
        Un campo vuoto vale il default del modello.
        """
        colors = {
            field.replace('color_', 'brand-').replace('_', '-'):
                getattr(self, field) or self._meta.get_field(field).default
            for field in self.COLOR_FIELDS
        }
        dark = colors['brand-black'], colors['brand-dark']
        colors['brand-accent-on-dark'] = lighten_for_dark(colors['brand-accent'], dark)
        colors['brand-gray-on-dark'] = lighten_for_dark(colors['brand-gray'], dark)
        colors['brand-gray-muted'] = lighten_while_readable(
            colors['brand-gray'], colors['brand-silver'])
        return colors

    def _parse_choices(self, text):
        """Parsa un campo testo in lista di tuple (codice, etichetta)."""
        choices = []
        if not text:
            return choices
        for line in text.strip().split('\n'):
            line = line.strip()
            if '|' in line:
                parts = line.split('|', 1)
                if len(parts) == 2:
                    choices.append((parts[0].strip(), parts[1].strip()))
        return choices

    def get_tribunali_choices(self):
        """Ritorna le choices per tribunali come lista di tuple."""
        return self._parse_choices(self.domiciliazioni_tribunali)
    
    def get_tipi_udienza_choices(self):
        """Ritorna le choices per tipi udienza come lista di tuple."""
        return self._parse_choices(self.domiciliazioni_tipi_udienza)
