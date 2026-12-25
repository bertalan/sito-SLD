"""
Il modulo di /domiciliazioni/: se la richiesta non viene registrata il cliente
legge perché e ritrova i dati, e sul server non resta nulla a metà.
"""
import json
import re
import time
from datetime import date
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError
from django.test import TestCase
from wagtail.models import Site

from domiciliazioni import views
from domiciliazioni.models import DomiciliazioniDocument, DomiciliazioniPage, DomiciliazioniSubmission
from sld_project.models import SiteSettings
from sld_project.tests import setup_wagtail_home
from tests.factories import PDF_BYTES, STUDIO_INBOX, DomiciliazioniSubmissionFactory, SiteSettingsFactory

FIELDS = {
    'nome_avvocato': "Avv. Luca D'Amico", 'email': 'luca@example.com', 'telefono': '+39 333 1234567',
    'ordine_appartenenza': 'Roma', 'tribunale': 'roma', 'tipo_udienza': 'civile',
    'sezione': 'III', 'giudice': 'Dott. Neri', 'numero_rg': '77/2098', 'parti_causa': 'Alfa c/ Beta',
    'data_udienza': '2098-01-06', 'ora_udienza': '09:30',
    'attivita_richieste': 'Mera comparizione\r\ne deposito', 'note': 'Citofono </script> 3',
}


def pdf(name='procura.pdf'):
    return SimpleUploadedFile(name, PDF_BYTES)


class DomiciliazioniFormTestCase(TestCase):

    def setUp(self):
        self.page = setup_wagtail_home().add_child(
            instance=DomiciliazioniPage(title='Domiciliazioni', slug='domiciliazioni'))
        SiteSettingsFactory()
        self.files_before = self.on_disk()

    def on_disk(self):
        return {path for path in Path(settings.PRIVATE_MEDIA_ROOT).rglob('*') if path.is_file()}

    def send(self, files=(), seconds=60, **fields):
        return self.client.post(self.page.url, {
            **FIELDS, 'privacy_consent': 'on', 'documents': list(files),
            '_form_ts': int(time.time()) - seconds, '_bot_check': '1:abc', **fields,
        })

    def assert_not_saved(self, response):
        """Il modulo ricompare con un solo avviso e non resta nulla. Ritorna il testo dell'avviso."""
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'domiciliazioni/domiciliazioni_page.html')
        self.assertFalse(DomiciliazioniSubmission.objects.exists())
        self.assertFalse(DomiciliazioniDocument.objects.exists())
        self.assertEqual(self.on_disk(), self.files_before)
        self.assertEqual(mail.outbox, [])
        self.assertContains(response, 'role="alert"', count=1)
        alert = re.search(r'<div [^>]*role="alert".*?<!-- fine avviso -->', response.content.decode(), re.S)
        return ' '.join(re.sub(r'<[^>]+>', ' ', alert[0]).split())

    def restored(self, response):
        """I dati che lo script della pagina rimette nel modulo."""
        content = re.search(r'<script id="dati-scritti" type="application/json">(.*?)</script>',
                            response.content.decode(), re.S)
        return json.loads(content[1])


class RefusedRequestTest(DomiciliazioniFormTestCase):

    def test_refused_file_is_explained(self):
        response = self.send([pdf(), SimpleUploadedFile('procura<b>.exe', b'MZ')])

        text = self.assert_not_saved(response)
        self.assertIn('La richiesta non è stata inviata', text)
        self.assertIn('File &quot;procura&lt;b&gt;.exe&quot;: Tipo di file non permesso', text)
        self.assertIn('.pdf', text)
        self.assertIn('allega di nuovo i documenti', text)
        self.assertNotIn('procura.pdf', text)

    def test_every_refused_file_is_listed(self):
        text = self.assert_not_saved(self.send([
            SimpleUploadedFile('finto.pdf', b'testo'),
            SimpleUploadedFile('grande.pdf', PDF_BYTES + b' ' * 10 * 1024 * 1024),
        ]))

        self.assertIn('File &quot;finto.pdf&quot;: Il contenuto del file non corrisponde', text)
        self.assertIn('File &quot;grande.pdf&quot;: Il file è troppo grande', text)
        self.assertNotIn('text/plain', text)

    def test_written_data_are_given_back(self):
        response = self.send([SimpleUploadedFile('procura.exe', b'MZ')])

        restored = self.restored(response)
        self.assertEqual({name: restored[name] for name in FIELDS}, FIELDS)
        self.assertNotIn('privacy_consent', restored)
        self.assertNotIn('csrfmiddlewaretoken', restored)

    def test_corrected_request_can_be_sent_at_once(self):
        """Chi sostituisce il file in pochi secondi non deve sembrare un bot."""
        refused = self.send([SimpleUploadedFile('procura.exe', b'MZ')], seconds=12)

        self.send([pdf()], _form_ts=self.restored(refused)['_form_ts'])

        self.assertEqual(DomiciliazioniDocument.objects.get().original_filename, 'procura.pdf')

    def test_invalid_field_is_named(self):
        for fields, text in (
            ({'email': 'luca@'}, 'Email: '),
            ({'nome_avvocato': ' '}, 'Nome e Cognome Avvocato: '),
            ({'numero_rg': '1' * 51}, 'Numero R.G.: '),
            ({'data_udienza': '2098-02-31'}, 'Data udienza: '),
        ):
            with self.subTest(fields=fields):
                self.assertIn(text, self.assert_not_saved(self.send(**fields)))

    def test_a_court_needs_case_number_and_hearing_date(self):
        SiteSettingsFactory(domiciliazioni_tribunali='lecce|Tribunali di Lecce\nunep|UNEP di Lecce')

        text = self.assert_not_saved(self.send(tribunale='lecce', numero_rg=' ', data_udienza=''))

        self.assertIn('Numero R.G.: ', text)
        self.assertIn('da assegnare', text)
        self.assertIn('Data udienza: ', text)

    def test_case_number_not_assigned_yet(self):
        self.send(tribunale='lecce', numero_rg='da assegnare')

        self.assertEqual(DomiciliazioniSubmission.objects.get().numero_rg, 'da assegnare')

    def test_blocked_request_does_not_tell_which_check_failed(self):
        with self.assertLogs('domiciliazioni', 'WARNING') as logs:
            texts = {self.assert_not_saved(response) for response in (
                self.send(seconds=1), self.send(seconds=9000), self.send(_form_ts=''),
                self.send(_bot_check=''), self.send(website_url='http://luca.example.com'),
            )}

        [text] = texts
        self.assertIn('Attendi qualche secondo', text)
        self.assertNotIn('luca', ''.join(logs.output))
        # Un modulo scaduto riparte da capo, altrimenti resterebbe scaduto
        self.assertNotIn('_form_ts', self.restored(self.send(seconds=9000)))


class UnexpectedErrorTest(DomiciliazioniFormTestCase):

    def fail(self, target, error):
        with patch(target, side_effect=error), self.assertLogs('domiciliazioni', 'ERROR') as logs:
            response = self.send([pdf('uno.pdf'), pdf('due.pdf')])
        self.assertNotIn('luca@example.com', ''.join(logs.output))
        self.assertIn(type(error).__name__, logs.output[0])
        return response

    def test_no_technical_text_and_nothing_left(self):
        for target in (
            'domiciliazioni.models.DomiciliazioniSubmission.save',
            'domiciliazioni.models.DomiciliazioniDocument.save',
        ):
            with self.subTest(target):
                response = self.fail(target, DatabaseError('duplicate key luca@example.com'))

                text = self.assert_not_saved(response)
                self.assertIn('Riprova tra qualche minuto oppure contatta lo studio', text)
                self.assertNotIn('duplicate', response.content.decode())
                self.assertEqual(self.restored(response)['numero_rg'], '77/2098')

    def test_second_file_failing_leaves_nothing(self):
        """Il primo documento è già su disco quando il secondo non si salva."""
        save = DomiciliazioniDocument.save
        outcomes = []

        def fail_the_second(document, *args, **kwargs):
            outcomes.append(document)
            if len(outcomes) == 2:
                raise DatabaseError
            save(document, *args, **kwargs)

        with patch.object(DomiciliazioniDocument, 'save', fail_the_second), \
                self.assertLogs('domiciliazioni', 'ERROR'):
            response = self.send([pdf('uno.pdf'), pdf('due.pdf')])

        self.assertEqual(len(outcomes), 2)
        self.assert_not_saved(response)

    def test_studio_contacts_only_if_filled(self):
        error = ('domiciliazioni.models.DomiciliazioniSubmission.save', DatabaseError())
        self.assertIn('nella pagina Contatti', self.assert_not_saved(self.fail(*error)))

        studio = SiteSettings.for_site(Site.objects.get(is_default_site=True))
        studio.phone, studio.email = '+39 0832 111111', 'info@bianchi.example.com'
        studio.save()
        text = self.assert_not_saved(self.fail(*error))
        self.assertIn('+39 0832 111111', text)
        self.assertIn('info@bianchi.example.com', text)


class SavedRequestTest(DomiciliazioniFormTestCase):

    def test_request_with_documents(self):
        response = self.send([pdf('uno.pdf'), pdf('due.pdf')])

        self.assertTemplateUsed(response, 'domiciliazioni/domiciliazioni_landing.html')
        submission = DomiciliazioniSubmission.objects.get()
        self.assertEqual((submission.data_udienza, submission.ora_udienza.strftime('%H:%M')),
                         (date(2098, 1, 6), '09:30'))
        self.assertEqual({d.original_filename for d in submission.documents.all()}, {'uno.pdf', 'due.pdf'})
        self.assertEqual(len(self.on_disk() - self.files_before), 2)
        self.assertEqual(len(mail.outbox), 2)

    def test_summary_shows_court_and_kind_of_hearing(self):
        SiteSettingsFactory(
            domiciliazioni_tribunali='unep|Ufficio UNEP di Lecce', domiciliazioni_tipi_udienza='penale|Udienza Penale')

        response = self.send(tribunale='unep', tipo_udienza='penale')

        self.assertContains(response, 'Ufficio UNEP di Lecce')
        self.assertContains(response, 'Udienza Penale')
        self.assertContains(response, '77/2098')
        [ics] = {email.attachments[0].content for email in mail.outbox}
        self.assertIn('LOCATION:Ufficio UNEP di Lecce - III\n', ics)

    def test_form_has_no_alert_before_sending(self):
        response = self.client.get(self.page.url)

        self.assertNotContains(response, 'role="alert"')
        self.assertNotContains(response, 'dati-scritti')

    def test_office_without_a_hearing(self):
        """Per l'UNEP il modulo non chiede né numero R.G. né data."""
        response = self.send(tribunale='unep', numero_rg='', data_udienza='', ora_udienza='')

        self.assertContains(response, 'Da definire')
        self.assertNotContains(response, 'Numero R.G.')
        self.assertIsNone(DomiciliazioniSubmission.objects.get().data_udienza)
        self.assertEqual(len(mail.outbox), 2)
        for email in mail.outbox:
            self.assertIn('Data udienza: Da definire', email.body)
            self.assertNotIn('.ics', email.body)
            self.assertEqual(email.attachments, [])

    def test_failed_emails_do_not_hide_that_the_request_was_received(self):
        with patch('django.core.mail.EmailMessage.send', side_effect=OSError('luca@example.com')), \
                self.assertLogs('domiciliazioni', 'ERROR') as logs:
            response = self.send()

        self.assertTemplateUsed(response, 'domiciliazioni/domiciliazioni_landing.html')
        submission = DomiciliazioniSubmission.objects.get()
        self.assertEqual(len(logs.output), 2)
        for line in logs.output:
            self.assertIn(f'n. {submission.pk}: OSError', line)
            self.assertNotIn('luca@example.com', line)


class OfficesTest(DomiciliazioniFormTestCase):
    """Uffici e città vengono dalla pagina o, se lì mancano, da Impostazioni Studio."""

    def presentation(self, **settings):
        """Il testo prima del modulo."""
        SiteSettingsFactory(domiciliazioni_tribunali='lecce|Tribunale di Lecce\nunep|UNEP di Lecce', **settings)
        content = self.client.get(self.page.url).content.decode()
        return ' '.join(re.sub(r'<[^>]+>', ' ', content[content.index('<h1'):content.index('<form')]).split())

    def test_page_left_empty(self):
        text = self.presentation(city='Lecce')

        self.assertIn('Tribunali coperti Tribunale di Lecce UNEP di Lecce Il servizio', text)
        self.assertIn('nelle udienze presso il Tribunale di Lecce, con la garanzia', text)
        self.assertNotIn('Roma', text)

    def test_page_and_city_left_empty(self):
        self.assertIn('nelle udienze, con la garanzia', self.presentation(city=''))

    def test_page_filled(self):
        self.page.tribunali = "Distretto della Corte d'Appello di Lecce"
        self.page.service_description = '<p>Anche negli uffici giudiziari.</p>'
        self.page.save()

        self.assertIn('Tribunali coperti Distretto della Corte d&#x27;Appello di Lecce Il servizio '
                      'Anche negli uffici giudiziari. Richiedi', self.presentation(city='Lecce'))


class PreviewTest(DomiciliazioniFormTestCase):

    def test_thank_you_page_opens_from_the_editor(self):
        for text in ('', '<p>A presto</p>'):
            with self.subTest(text):
                self.page.thank_you_text = text
                response = self.page.make_preview_request(preview_mode='landing')
                self.assertEqual(response.status_code, 200)
                self.assertIn(text or 'Ti contatteremo', response.content.decode())


class MissedAlertTest(DomiciliazioniFormTestCase):
    """Un avviso allo studio non partito si ritenta con la richiesta successiva, come per i lead."""

    REFUSED = {'side_effect': OSError('luca@example.com')}

    def send_without_mail(self, files=(), **fields):
        with patch('django.core.mail.EmailMessage.send', **self.REFUSED), \
                self.assertLogs('domiciliazioni', 'ERROR'):
            self.send(files, **fields)
        return DomiciliazioniSubmission.objects.latest('pk')

    def to_studio(self):
        return [email for email in mail.outbox if email.to == [STUDIO_INBOX]]

    def test_missed_alert_leaves_with_the_next_request(self):
        missed = self.send_without_mail([pdf()], numero_rg='1/2098')
        self.assertIsNone(missed.studio_notified_at)

        self.send(numero_rg='2/2098', email='anna@example.com')

        new, late = self.to_studio()
        self.assertIn('R.G. 2/2098', new.subject)
        self.assertIn('R.G. 1/2098', late.subject)
        self.assertEqual(late.reply_to, ['luca@example.com'])
        self.assertFalse(DomiciliazioniSubmission.objects.filter(studio_notified_at=None).exists())
        # Al collega di prima non si scrive: la sua richiesta l'ha già vista registrata
        self.assertEqual([email.to for email in mail.outbox if email not in (new, late)], [['anna@example.com']])

    def test_late_alert_leaves_even_if_the_documents_were_too_big(self):
        """Se la posta ha rifiutato i documenti, rimandarli fallirebbe ogni volta."""
        self.send_without_mail([pdf()], numero_rg='1/2098')

        self.send([pdf()], numero_rg='2/2098')

        new, late = self.to_studio()
        self.assertEqual([a.filename for a in new.attachments][1:], ['procura.pdf'])
        self.assertEqual([a.filename for a in late.attachments], ['udienza-roma-1-2098-20980106.ics'])
        self.assertIn('Documenti allegati: 1 (da scaricare dal pannello, nella richiesta)', late.body)
        self.assertNotIn('da scaricare', new.body)

    def test_sent_alerts_are_not_repeated(self):
        self.send(numero_rg='1/2098')
        self.send(numero_rg='2/2098')

        self.assertEqual(len(self.to_studio()), 2)

    def test_requests_the_studio_already_knows(self):
        """Una l'ha già presa in carico, l'altra l'ha scritta lo studio dal pannello."""
        DomiciliazioniSubmissionFactory(page=self.page, status='accepted')
        DomiciliazioniSubmissionFactory(page=None)

        self.send()

        self.assertEqual(len(self.to_studio()), 1)

    def test_only_a_few_at_a_time(self):
        """Il collega aspetta la risposta della pagina."""
        for number in range(4):
            self.send_without_mail(numero_rg=f'{number}/2098')

        self.send(numero_rg='5/2098')

        self.assertEqual(len(self.to_studio()), 4)
        self.assertEqual(DomiciliazioniSubmission.objects.get(studio_notified_at=None).numero_rg, '3/2098')

    def test_one_broken_request_does_not_stop_the_page_or_the_others(self):
        broken = self.send_without_mail(numero_rg='1/2098')
        self.send_without_mail(numero_rg='2/2098')
        generate = views.generate_domiciliazione_ical

        with patch.object(views, 'generate_domiciliazione_ical',
                          lambda s: 1 / 0 if s.pk == broken.pk else generate(s)), \
                self.assertLogs('domiciliazioni', 'ERROR') as logs:
            response = self.send(numero_rg='3/2098')

        self.assertTemplateUsed(response, 'domiciliazioni/domiciliazioni_landing.html')
        self.assertIn(f'n. {broken.pk}: ZeroDivisionError', logs.output[0])
        self.assertEqual(DomiciliazioniSubmission.objects.get(studio_notified_at=None), broken)

    def test_missing_alert_email_is_retried_too(self):
        SiteSettingsFactory(alert_email='')
        with self.assertLogs(level='ERROR'):
            self.send(numero_rg='1/2098')
        self.assertIsNone(DomiciliazioniSubmission.objects.get().studio_notified_at)

        SiteSettingsFactory()
        self.send(numero_rg='2/2098')

        self.assertEqual(len(self.to_studio()), 2)


class NotifiedAtMigrationTest(TestCase):
    """La migrazione 0005: le richieste arrivate prima non fanno partire avvisi."""

    def test_old_requests_count_as_notified(self):
        migration = import_module('domiciliazioni.migrations.0005_studio_notified_at')
        old = DomiciliazioniSubmissionFactory()

        migration.mark_as_notified(apps, None)

        old.refresh_from_db()
        self.assertEqual(old.studio_notified_at, old.submit_time)
        self.assertTrue(all(operation.reversible for operation in migration.Migration.operations))
