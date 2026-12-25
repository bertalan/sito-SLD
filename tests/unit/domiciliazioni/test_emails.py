"""
Email e invito di calendario di una domiciliazione, allo studio e al collega.
"""
from datetime import date
from email import message_from_bytes

from django.core import mail
from django.test import TestCase, override_settings
from icalendar import Calendar

from domiciliazioni.models import DomiciliazioniDocument
from domiciliazioni.views import send_domiciliazione_notification
from tests.factories import DomiciliazioniDocumentFactory, DomiciliazioniSubmissionFactory, SiteSettingsFactory
from tests.studio import FAKE_STUDIO, StudioDataMixin


@override_settings(**FAKE_STUDIO)
class StudioDataTest(StudioDataMixin, TestCase):
    """I dati dello studio vengono solo da Impostazioni Studio."""

    def send(self):
        mail.outbox = []
        send_domiciliazione_notification(DomiciliazioniSubmissionFactory(email='collega@example.com'))
        to_studio, to_colleague = mail.outbox
        self.assertEqual(to_colleague.to, ['collega@example.com'])
        for email in mail.outbox:
            self.assert_nothing_missing_shows(email.body)
            self.assert_nothing_missing_shows(email.attachments[0].content)
        [event] = Calendar.from_ical(to_studio.attachments[0].content).walk('VEVENT')
        return to_studio, to_colleague, event

    def test_missing_data_are_left_out_with_their_label(self):
        to_studio, to_colleague, event = self.send()

        self.assertTrue(to_colleague.body.endswith('-- \nStudio Legale\n'))
        self.assertTrue(event['DESCRIPTION'].endswith('---\nStudio Legale'))
        self.assertNotIn('ORGANIZER', event)

    def test_filled_data_are_shown(self):
        self.fill_studio()

        to_studio, to_colleague, event = self.send()

        self.assertTrue(to_colleague.body.endswith(
            '-- \nAvv. Anna Bianchi\nPiazza Mazzini 72\nEmail: info@bianchi.example.com\n'
            'PEC: bianchi@pec.bianchi.example.com\nTel: +39 0832 111111\nWeb: www.bianchi.example.com\n'))
        self.assertTrue(event['DESCRIPTION'].endswith(
            'Studio Legale Bianchi\n+39 0832 111111\ninfo@bianchi.example.com'))
        self.assertEqual(event['ORGANIZER'], 'mailto:info@bianchi.example.com')


class ColleagueDataTest(TestCase):
    """Quello che scrive il collega resta testo: non tocca intestazioni o calendario."""

    def setUp(self):
        SiteSettingsFactory()

    def send(self, **fields):
        document = DomiciliazioniDocumentFactory(submission=DomiciliazioniSubmissionFactory(**fields))
        DomiciliazioniDocument.objects.filter(pk=document.pk).update(original_filename='atto\r\nX: 1.pdf')
        send_domiciliazione_notification(document.submission)
        return mail.outbox

    def test_line_breaks_do_not_stop_the_emails_or_add_headers(self):
        to_studio, to_colleague = self.send(
            email='collega@example.com', nome_avvocato='Avv. Bianchi\r\nBcc: altro@example.com',
            numero_rg='12/2098\r\nBcc: altro@example.com', tribunale='roma"\r\nBcc: x@example.com')

        self.assertEqual(to_studio.reply_to, ['collega@example.com'])
        for email in mail.outbox:
            message = email.message()
            self.assertIn('R.G. 12/2098 Bcc: altro@example.com', str(message['Subject']))
            message = message_from_bytes(message.as_bytes())  # come lo legge chi lo riceve
            headers = {name for part in message.walk() for name in part.keys()}
            self.assertFalse(headers & {'Bcc', 'X'}, headers)
        names = [attachment.filename for attachment in to_studio.attachments]
        self.assertRegex(names[0], r'^udienza-[\w.-]+\.ics$')
        self.assertEqual(names[1], 'atto X: 1.pdf')

    def test_usual_calendar_filename(self):
        [to_studio, _] = self.send(numero_rg='1234 / 2098', tribunale='corte_appello',
                                   data_udienza=date(2098, 1, 6))

        self.assertEqual(to_studio.attachments[0].filename, 'udienza-corte_appello-1234-2098-20980106.ics')

    def test_colleague_data_cannot_change_the_calendar_event(self):
        [to_studio, _] = self.send(
            email='collega@example.com', nome_avvocato='Bianchi;X=1:y\r\nSUMMARY:finto',
            numero_rg='12/2098\r\nEND:VALARM', tribunale='tar, sez;\r\nEND:VALARM', note='Uno\r\nEND:VEVENT')

        content = to_studio.attachments[0].content
        self.assertNotIn('\r', content)
        [event] = Calendar.from_ical(content).walk('VEVENT')
        self.assertEqual(event['SUMMARY'], 'Udienza 12/2098\nEND:VALARM - tar, sez;\nEND:VALARM')
        self.assertIn('Uno\nEND:VEVENT', event['DESCRIPTION'])
        self.assertEqual(event['ATTENDEE'].params['CN'], 'Bianchi;X=1:y SUMMARY:finto')
        self.assertEqual(len(event.walk('VALARM')), 3)
