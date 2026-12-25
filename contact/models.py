from http import HTTPMethod

from django.conf import settings
from django.db import models
from modelcluster.fields import ParentalKey
from wagtail.models import Page
from wagtail.fields import RichTextField
from wagtail.admin.panels import FieldPanel, InlinePanel, MultiFieldPanel
from wagtail.contrib.forms.models import AbstractEmailForm, AbstractFormField
from wagtail.snippets.models import register_snippet


class ContactFormField(AbstractFormField):
    """Campo form per la pagina contatti."""
    page = ParentalKey('ContactPage', on_delete=models.CASCADE, related_name='form_fields')


class ContactPage(AbstractEmailForm):
    """Pagina contatti: mostra recapiti e mappa dello studio."""

    # Il template non mostra il form: un POST può essere solo spam. Per
    # riattivarlo servono il form nel template, il POST qui e un limite di invii.
    allowed_http_methods = [HTTPMethod.GET, HTTPMethod.HEAD, HTTPMethod.OPTIONS]

    intro = RichTextField("Introduzione", blank=True)
    thank_you_text = RichTextField("Testo ringraziamento", blank=True)
    
    # Info studio - ora gestite da SiteSettings
    # I campi seguenti sono deprecati e verranno rimossi in una migrazione futura
    
    content_panels = AbstractEmailForm.content_panels + [
        FieldPanel('intro'),
        InlinePanel('form_fields', label="Campi del form"),
        FieldPanel('thank_you_text'),
        MultiFieldPanel([
            FieldPanel('to_address'),
            FieldPanel('from_address'),
            FieldPanel('subject'),
        ], heading="Email"),
    ]
    
    def get_context(self, request, *args, **kwargs):
        return super().get_context(request, *args, **kwargs) | {'slot_duration': settings.BOOKING_SLOT_DURATION}

    class Meta:
        verbose_name = "Pagina Contatti"


@register_snippet
class SocialLink(models.Model):
    """Link social media."""
    
    PLATFORMS = [
        ('facebook', 'Facebook'),
        ('twitter', 'Twitter/X'),
        ('linkedin', 'LinkedIn'),
    ]
    
    platform = models.CharField("Piattaforma", max_length=20, choices=PLATFORMS)
    url = models.URLField("URL")
    is_active = models.BooleanField("Attivo", default=True)
    
    panels = [
        FieldPanel('platform'),
        FieldPanel('url'),
        FieldPanel('is_active'),
    ]
    
    class Meta:
        verbose_name = "Link Social"
        verbose_name_plural = "Link Social"
    
    def __str__(self):
        return self.get_platform_display()
