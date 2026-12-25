"""
Impostazioni Studio, pannello Email: "Email visibile ai clienti" e "Email che riceve gli
avvisi del sito" sono indipendenti. Nessuna delle due prende il posto dell'altra.
"""
from importlib import import_module
from io import StringIO
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from wagtail.models import Site

from articles.models import ArticleIndexPage
from booking import email_service
from contact.models import ContactPage
from domiciliazioni.models import DomiciliazioniPage
from domiciliazioni.views import send_domiciliazione_notification
from home.templatetags.seo_tags import b64encode
from sld_project.models import SiteSettings
from sld_project.tests import setup_wagtail_home
from tests.factories import AppointmentFactory, DomiciliazioniSubmissionFactory, SiteSettingsFactory

ALERTS, CONTACTS, SENDER = 'avvisi@interno.test', 'info@studio.test', 'sito@server.test'
CUSTOMER = 'cliente@esempio.test'


@override_settings(DEFAULT_FROM_EMAIL=SENDER)
class AlertEmailTestCase(TestCase):

    def appointment(self, **fields):
        return AppointmentFactory(email=CUSTOMER, **{'confirmed': True, **fields})

    def resend_from_admin(self):
        self.client.force_login(User.objects.get_or_create(
            username='admin', is_staff=True, is_superuser=True)[0])
        url = reverse('wagtail_bulk_action', args=['booking', 'appointment', 'resend_email'])
        self.client.post(f'{url}?id={self.appointment().pk}')

    def check_mail(self):
        # Il comando prova anche a collegarsi al server di posta: qui no
        with patch('socket.create_connection', side_effect=ConnectionRefusedError):
            call_command('test_email', stdout=StringIO())

    def senders(self):
        """Ogni funzione che scrive allo studio, da sola o insieme al cliente."""
        return {
            'prenotazione': lambda: email_service.send_booking_confirmation(self.appointment()),
            'reinvia email': self.resend_from_admin,
            'pagamento da verificare': lambda: email_service.send_payment_alert(
                self.appointment(), 1, 'ORDINE1', None, 'prova'),
            'pagamento senza prenotazione': lambda: email_service.send_payment_alert(
                None, 1, 'ORDINE1', None, 'prova'),
            'da ricontattare': lambda: email_service.send_lead_alert(
                self.appointment(confirmed=False, lead=True), 'prova'),
            'domiciliazione': lambda: send_domiciliazione_notification(
                DomiciliazioniSubmissionFactory(email=CUSTOMER)),
            'prova della posta': self.check_mail,
        }

    def write_to_customer(self):
        """Tutte le email che il sito manda ai clienti."""
        mail.outbox = []
        email_service.send_booking_confirmation(self.appointment(video=True))
        email_service.send_payment_link_email(self.appointment(), 'https://studio.test/paga')
        email_service.send_refund_notification(self.appointment(), 'RIMBORSO1')
        send_domiciliazione_notification(DomiciliazioniSubmissionFactory(email=CUSTOMER))
        to_customer = [email for email in mail.outbox if email.to == [CUSTOMER]]
        self.assertEqual(len(to_customer), 4)
        return to_customer


class RecipientTest(AlertEmailTestCase):

    def test_alerts_go_only_to_the_alert_email(self):
        for contacts in (CONTACTS, 'altra@studio.test', ''):
            SiteSettingsFactory(alert_email=ALERTS, email=contacts)
            for name, send in self.senders().items():
                with self.subTest(name, contacts=contacts):
                    mail.outbox = []

                    send()

                    # Tutti i destinatari: to, cc e bcc
                    recipients = [email.recipients() for email in mail.outbox]
                    self.assertEqual(recipients.count([ALERTS]), 1)
                    self.assertLessEqual({address for r in recipients for address in r}, {ALERTS, CUSTOMER})

    def test_every_email_leaves_from_the_server_mailbox(self):
        SiteSettingsFactory(alert_email=ALERTS, email=CONTACTS)

        for send in self.senders().values():
            send()
        senders = {email.from_email for email in [*mail.outbox, *self.write_to_customer()]}

        self.assertEqual(senders, {SENDER})

    def test_customers_answer_to_the_visible_email(self):
        for contacts, reply_to in ((CONTACTS, [CONTACTS]), ('', [])):
            SiteSettingsFactory(alert_email=ALERTS, email=contacts)
            for email in self.write_to_customer():
                with self.subTest(email.subject, contacts=contacts):
                    self.assertEqual(email.reply_to, reply_to)


class PrivacyTest(AlertEmailTestCase):
    """I clienti non vedono l'email degli avvisi, nemmeno se quella visibile manca."""

    def configurations(self):
        for contacts in (CONTACTS, ''):
            SiteSettingsFactory(alert_email=ALERTS, email=contacts)
            yield contacts

    def test_emails(self):
        for contacts in self.configurations():
            for email in self.write_to_customer():
                with self.subTest(email.subject, contacts=contacts):
                    # Con le intestazioni. Le parti a sé, perché nel messaggio sono codificate
                    parts = [str(email.message()), email.body, *(a.content for a in email.alternatives),
                             *(a.content for a in email.attachments)]
                    for part in parts:
                        self.assertNotIn(ALERTS, part)

    def test_calendar_files(self):
        """Anche quelli dello studio, che può inoltrarli."""
        for contacts in self.configurations():
            mail.outbox = []
            appointment = self.appointment()
            email_service.send_booking_confirmation(appointment)
            send_domiciliazione_notification(DomiciliazioniSubmissionFactory(email=CUSTOMER))
            files = [a.content for email in mail.outbox for a in email.attachments]
            self.client.force_login(User.objects.get_or_create(
                username='admin', is_staff=True, is_superuser=True)[0])
            files.append(self.client.get(
                reverse('booking_download_ics', args=[appointment.pk])).content.decode())

            self.assertEqual(len(files), 5)
            for content in files:
                self.assertIn('BEGIN:VEVENT', content)
                self.assertNotIn(ALERTS, content)

    def test_public_pages(self):
        home = setup_wagtail_home()
        for page in (ContactPage(title='Contatti', slug='contatti'),
                     ArticleIndexPage(title='Articoli', slug='articoli'),
                     DomiciliazioniPage(title='Domiciliazioni', slug='domiciliazioni')):
            home.add_child(instance=page)
        for contacts in self.configurations():
            for url in ('/', '/contatti/', '/articoli/', '/articoli/feed/', '/domiciliazioni/', '/prenota/',
                        '/prenota/richiesta-ricevuta/', '/privacy/', '/termini/', '/non-esiste/'):
                with self.subTest(url, contacts=contacts):
                    content = self.client.get(url).content.decode()
                    self.assertTrue(content)
                    self.assertNotIn(ALERTS, content)
                    self.assertNotIn(b64encode(ALERTS), content)


class MissingAlertEmailTest(AlertEmailTestCase):
    """Un errore chiaro nei log. Il cliente riceve lo stesso la sua email."""

    def setUp(self):
        SiteSettingsFactory(alert_email='', email=CONTACTS)

    def test_customer_is_served_anyway(self):
        for name in ('prenotazione', 'reinvia email', 'domiciliazione'):
            with self.subTest(name), self.assertLogs(level='ERROR') as logs:
                mail.outbox = []

                self.senders()[name]()

                self.assertEqual([email.recipients() for email in mail.outbox], [[CUSTOMER]])
                self.assertIn('Impostazioni > Impostazioni Studio > Email', ' '.join(logs.output))

    def test_mail_check_says_what_to_do(self):
        with self.assertLogs(level='ERROR'), self.assertRaisesMessage(CommandError, 'Impostazioni Studio'):
            self.check_mail()

        self.assertEqual(mail.outbox, [])


class AdminFormTest(TestCase):

    def setUp(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        SiteSettingsFactory(alert_email=ALERTS)
        self.url = reverse('wagtailsettings:edit', args=[
            'sld_project', 'sitesettings', Site.objects.get(is_default_site=True).pk])

    def test_email_panel(self):
        content = self.client.get(self.url).content.decode()

        parts = ['📧 Email', 'Email visibile ai clienti', 'name="email"', 'PEC visibile ai clienti',
                 'name="email_pec"', 'Email che riceve gli avvisi del sito', 'name="alert_email"', 'name="phone"']
        positions = [content.index(part) for part in parts]
        self.assertEqual(positions, sorted(positions))
        # La posta si configura sul server: qui questi campi non avevano effetto
        for name in ('email_host', 'email_port', 'email_use_tls', 'email_host_user', 'email_host_password',
                     'email_from_address'):
            self.assertNotIn(f'name="{name}"', content)

    def test_alert_email_is_required(self):
        for alert_email in ('', 'nuova@interno.test'):
            form = self.client.get(self.url).context['form']
            data = {form.add_prefix(name): form[name].value() or '' for name in form.fields}

            response = self.client.post(self.url, {**data, 'alert_email': alert_email})

            saved = SiteSettings.get_current().alert_email
            if alert_email:
                self.assertRedirects(response, self.url)
                self.assertEqual(saved, alert_email)
            else:
                self.assertEqual(list(response.context['form'].errors), ['alert_email'])
                self.assertEqual(saved, ALERTS)


class AlertEmailMigrationTest(TestCase):
    """La migrazione 0020 copia una volta l'indirizzo che lo studio usa già."""

    def test_contact_email_is_copied(self):
        migration = import_module('sld_project.migrations.0020_alert_email')
        for contacts in (CONTACTS, ''):
            SiteSettingsFactory(alert_email='', email=contacts)

            migration.copy_contact_email(apps, None)

            self.assertEqual(SiteSettings.get_current().alert_email, contacts)
