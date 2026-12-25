"""
Impostazioni Studio: ciò che si salva nel pannello cambia le pagine e le email.
"""
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from wagtail.models import Site

from booking import email_service
from domiciliazioni.views import send_domiciliazione_notification
from sld_project.models import SiteSettings
from sld_project.tests import setup_wagtail_home
from tests.factories import STUDIO_INBOX, AppointmentFactory, DomiciliazioniSubmissionFactory, SiteSettingsFactory
from tests.panel import PanelMixin


class StudioSettingsTest(PanelMixin, TestCase):

    def setUp(self):
        super().setUp()
        setup_wagtail_home()
        SiteSettingsFactory()

    def settings_page(self):
        return self.open(reverse('wagtailsettings:edit', args=[
            'sld_project', 'sitesettings', Site.objects.get(is_default_site=True).pk]))

    def save(self, **changes):
        return self.fill(self.settings_page(), 'studio_name', **changes)

    def test_every_panel_is_there(self):
        page = self.settings_page()

        for heading in ('Identità Studio', '🎨 Colori', '📧 Email', 'Contatti', 'Sede', 'Web & Social',
                        'Videochiamate', '📋 Domiciliazioni', '💳 Prenotazioni', '📊 Analytics',
                        '📄 Pagine Legali'):
            with self.subTest(heading):
                self.assertIn(heading, page.text)

    def test_saving_without_changes_changes_nothing(self):
        SiteSettingsFactory(phone='+39 0832 111111', privacy_policy='Prima riga\nSeconda riga')
        before = SiteSettings.objects.values().get()

        self.save()

        after = SiteSettings.objects.values().get()
        # Il browser, come il client dei test, manda gli a capo dei testi in un altro modo
        self.assertEqual({k: str(v).replace('\r\n', '\n') for k, v in after.items()},
                         {k: str(v) for k, v in before.items()})

    def test_colors_and_contacts_reach_the_pages(self):
        page = self.save(color_accent='#005a9c', studio_name='Studio Legale Bianchi', phone='+39 0832 111111')

        self.assertIn('Studio Legale Bianchi', page.form('studio_name')[1]['studio_name'])
        for url in ('/', '/prenota/'):
            with self.subTest(url):
                html = self.client.get(url).content.decode()
                for shown in ('#005a9c', 'Studio Legale Bianchi', '+39 0832 111111'):
                    self.assertIn(shown, html)
                self.assertNotIn(SiteSettings._meta.get_field('color_accent').default, html)

    def test_alerts_go_to_the_new_address(self):
        self.save(alert_email='nuovi-avvisi@interno.test')

        email_service.send_booking_confirmation(AppointmentFactory(confirmed=True))
        send_domiciliazione_notification(DomiciliazioniSubmissionFactory())

        recipients = [address for email in mail.outbox for address in email.to]
        self.assertEqual(recipients.count('nuovi-avvisi@interno.test'), 2)
        self.assertNotIn(STUDIO_INBOX, recipients)

    def test_hearing_places_reach_the_public_form(self):
        from domiciliazioni.models import DomiciliazioniPage
        page = setup_wagtail_home().add_child(instance=DomiciliazioniPage(title='Domiciliazioni', slug='udienze'))

        self.save(domiciliazioni_tribunali='lecce|Tribunale di Lecce\nbrindisi|Tribunale di Brindisi')

        self.assertContains(self.client.get(page.url), 'Tribunale di Brindisi')
        self.assertNotContains(self.client.get(page.url), 'Tribunale di Roma')

    def test_price_reaches_the_booking_page_and_the_payment(self):
        self.save(booking_price_cents='7550')

        self.assertContains(self.client.get('/prenota/'), '€75,50')
        self.assertEqual(AppointmentFactory(slot_count=2).total_price_cents, 15100)

    def test_price_written_in_euros_is_refused(self):
        page = self.save(booking_price_cents='60')

        self.assertIn('per 60 € scrivi 6000', page.text)
        self.assertEqual(SiteSettings.get_current().booking_price_cents, 6000)

    def test_only_fields_with_an_effect_are_shown(self):
        page = self.settings_page()

        for name in ('booking_slot_duration', 'google_calendar_cache_ttl'):
            self.assertIsNone(page.soup.find(attrs={'name': name}))
