"""
Email di prenotazione, link di pagamento, rimborso e avvisi allo studio.
"""
import smtplib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from icalendar import Calendar

from booking import email_service
from tests.factories import STUDIO_INBOX, AppointmentFactory, SiteSettingsFactory
from tests.studio import FAKE_STUDIO, StudioDataMixin


def send_all(appointment):
    """Tutte le email che partono per una prenotazione, dalla prima all'ultima."""
    email_service.send_booking_confirmation(appointment)
    email_service.send_payment_link_email(appointment, 'https://example.com/paga')
    email_service.send_refund_notification(appointment, 'RIMBORSO1')


class EmailLogTest(TestCase):
    """Nei log c'è la prenotazione, non il cliente."""

    def setUp(self):
        SiteSettingsFactory()

    def logged(self, appointment):
        with self.assertLogs('booking', 'DEBUG') as logs:
            send_all(appointment)
            for alert in (
                lambda: email_service.send_payment_alert(appointment, appointment.pk, 'ORDINE1', None, 'prova'),
                lambda: email_service.send_lead_alert(appointment, 'prova'),
            ):
                try:
                    alert()
                except smtplib.SMTPException:
                    pass  # lo registra il chiamante
        for line in logs.output:
            self.assertIn(str(appointment.pk), line)
            for private in (appointment.email, appointment.first_name, appointment.phone, STUDIO_INBOX):
                self.assertNotIn(private, line)
        return logs.output

    def test_successful_emails(self):
        self.logged(AppointmentFactory(confirmed=True))

        self.assertEqual(len(mail.outbox), 6)

    def test_failed_emails(self):
        appointment = AppointmentFactory(confirmed=True)
        refusal = smtplib.SMTPRecipientsRefused({
            appointment.email: (550, b'no'), STUDIO_INBOX: (550, b'no')})

        with patch('django.core.mail.EmailMessage.send', side_effect=refusal):
            output = self.logged(appointment)

        # Cliente, studio, link di pagamento, rimborso: ognuno una volta sola
        errors = [line for line in output if line.startswith('ERROR')]
        self.assertEqual(len(errors), 4)
        for line in errors:
            self.assertIn('SMTPRecipientsRefused', line)


@override_settings(**FAKE_STUDIO)
class StudioDataTest(StudioDataMixin, TestCase):
    """I dati dello studio vengono solo da Impostazioni Studio."""

    def bodies(self):
        """Il testo di tutte le email a un cliente, HTML e calendario compresi."""
        mail.outbox = []
        for fields in ({}, {'video': True}):
            send_all(AppointmentFactory(confirmed=True, **fields))
        texts = []
        for email in mail.outbox:
            texts.append(email.body)
            texts.extend(alternative.content for alternative in email.alternatives)
            texts.extend(attachment.content for attachment in email.attachments)
        self.assertEqual(len(texts), 8 + 2 + 4)
        return texts

    def test_missing_data_are_left_out_with_their_label(self):
        for text in self.bodies():
            self.assert_nothing_missing_shows(text)
            self.assertNotIn('Tel:', text)

    def test_filled_data_are_shown(self):
        self.fill_studio()

        for text in self.bodies():
            for name in ('phone', 'email'):
                if 'NUOVA PRENOTAZIONE' not in text:
                    self.assertIn(self.STUDIO[name], text)
            self.assert_nothing_missing_shows(text)
        [to_customer, *_] = mail.outbox
        for name, value in self.STUDIO.items():
            if name != 'studio_name':  # firma l'avvocato
                self.assertIn(value, to_customer.body)

    def test_mobile_number_replaces_a_missing_phone(self):
        self.fill_studio(phone='', mobile_phone='+39 333 0000000')

        self.assertIn('Tel: +39 333 0000000', self.bodies()[0])

    def test_calendar_event(self):
        """L'evento resta valido anche senza i dati dello studio."""
        self.bodies()
        [event] = Calendar.from_ical(mail.outbox[0].attachments[0].content).walk('VEVENT')
        self.assertNotIn('ORGANIZER', event)
        self.assertEqual(event['LOCATION'], 'Studio Legale')

        self.fill_studio()
        self.bodies()
        [event] = Calendar.from_ical(mail.outbox[0].attachments[0].content).walk('VEVENT')
        self.assertEqual(event['ORGANIZER'], 'mailto:info@bianchi.example.com')
        self.assertEqual(event['LOCATION'], 'Studio Legale Bianchi - Piazza Mazzini 72')
        self.assertIn('Note del cliente:\nRichiesta di consulenza', event['DESCRIPTION'])
        self.assertTrue(event['UID'].endswith('@bianchi.example.com'))

    def test_calendar_downloaded_from_the_admin(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        url = reverse('booking_download_ics', args=[AppointmentFactory().pk])

        [event] = Calendar.from_ical(self.client.get(url).content).walk('VEVENT')
        self.assertNotIn('LOCATION', event)
        self.assertNotIn('ORGANIZER', event)

        self.fill_studio()
        [event] = Calendar.from_ical(self.client.get(url).content).walk('VEVENT')
        self.assertEqual(event['LOCATION'], 'Piazza Mazzini 72')
        self.assertEqual(event['ORGANIZER'], 'mailto:info@bianchi.example.com')


class CustomerDataTest(TestCase):
    """Quello che scrive il cliente resta testo: non tocca intestazioni, calendario o HTML."""

    def setUp(self):
        SiteSettingsFactory()

    def test_studio_emails_are_answered_to_the_customer(self):
        appointment = AppointmentFactory(confirmed=True)
        email_service.send_booking_confirmation(appointment)
        email_service.send_payment_alert(appointment, appointment.pk, 'ORDINE1', None, 'prova')
        email_service.send_lead_alert(appointment, 'prova')

        to_studio = [email for email in mail.outbox if email.to == [STUDIO_INBOX]]
        self.assertEqual([email.reply_to for email in to_studio], [[appointment.email]] * 3)

    def test_line_breaks_do_not_stop_the_email_or_add_headers(self):
        appointment = AppointmentFactory(
            confirmed=True, first_name='Anna\r\nBcc: altro@example.com', last_name='Verdi\x1b\u2028X')

        send_all(appointment)

        self.assertEqual(len(mail.outbox), 4)
        message = mail.outbox[1].message()
        self.assertEqual(
            message['Subject'].split(' - ')[0], 'Nuova prenotazione: Anna Bcc: altro@example.com Verdi X')
        self.assertNotIn('Bcc', message)

    def test_customer_data_cannot_change_the_calendar_event(self):
        appointment = AppointmentFactory(
            confirmed=True, first_name='Anna;ROLE=CHAIR:x', last_name='"Verdi"\r\nSUMMARY:finto',
            notes='Prima riga\r\nEND:VEVENT\rSUMMARY:finto; a, b')

        email_service.send_booking_confirmation(appointment)

        content = mail.outbox[0].attachments[0].content
        self.assertNotIn('\r', content)
        [event] = Calendar.from_ical(content).walk('VEVENT')
        self.assertEqual(event['SUMMARY'], 'Consulenza legale - Studio Legale')
        self.assertTrue(event['DESCRIPTION'].endswith('Prima riga\nEND:VEVENT\nSUMMARY:finto; a, b'))
        self.assertEqual(event['ATTENDEE'], f'mailto:{appointment.email}')
        self.assertEqual(event['ATTENDEE'].params['CN'], "Anna;ROLE=CHAIR:x 'Verdi' SUMMARY:finto")
        self.assertNotIn('ROLE', event['ATTENDEE'].params)
        self.assertEqual(len(event.walk('VALARM')), 2)

    def test_customer_data_are_escaped_in_html(self):
        appointment = AppointmentFactory(refunded=True, first_name='<img src=x> & Anna')

        email_service.send_refund_notification(appointment, '<b>R1</b>')

        [html] = [alternative.content for alternative in mail.outbox[0].alternatives]
        self.assertIn('Gentile <strong>&lt;img src=x&gt; &amp; Anna</strong>', html)
        self.assertIn('&lt;b&gt;R1&lt;/b&gt;', html)
        self.assertNotIn('<img', html)
        self.assertIn('Gentile <img src=x> & Anna,', mail.outbox[0].body)
