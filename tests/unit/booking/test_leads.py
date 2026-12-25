"""
Richieste senza pagamento: quando quello online non può partire, la richiesta
resta come lead e lo studio ricontatta il cliente.
"""
import re
import smtplib
import time as clock
from datetime import time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from booking.models import Appointment, AppointmentAttachment
from sld_project.models import SiteSettings
from tests.factories import (
    FREE_MONDAY, PDF_BYTES, STUDIO_INBOX, AppointmentFactory, AvailabilityRuleFactory, SiteSettingsFactory,
)
from tests.paypal import LivePaymentTestCase

RECEIVED_URL = '/prenota/richiesta-ricevuta/'

payments_off = override_settings(STRIPE_MODE='off', PAYPAL_MODE='off')


class LeadTestCase(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        self.monday = today + timedelta(days=7 - today.weekday())
        AvailabilityRuleFactory()

    def book(self, *, files=(), **fields):
        """Invia il modulo come fa il browser."""
        return self.client.post('/prenota/checkout/', {
            'first_name': 'Anna', 'last_name': 'Verdi', 'email': 'anna@example.com',
            'phone': '+39 333 1234567', 'notes': 'Sfratto per morosità',
            'consultation_type': 'video', 'date': self.monday.isoformat(), 'time': '10:00',
            'slot_count': 2, 'payment_method': 'deferred',
            'attachments': [SimpleUploadedFile(name, PDF_BYTES + name.encode()) for name in files],
            **fields,
        })

    def assert_received(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {'url': RECEIVED_URL})

    def assert_refused(self, response, text):
        self.assertEqual(response.status_code, 400)
        self.assertIn(text, response.json()['error'])
        self.assertFalse(Appointment.objects.exists())
        self.assertEqual(self.paypal.calls, [])
        self.assertEqual(mail.outbox, [])


@payments_off
class PaymentsOffTest(LeadTestCase):

    def test_request_is_kept_as_a_lead(self):
        with patch('stripe.checkout.Session.create') as stripe_session:
            self.assert_received(self.book(files=['contratto.pdf', 'visura.pdf']))

        [lead] = Appointment.objects.all()
        self.assertEqual(lead.get_status_display(), 'Da ricontattare')
        self.assertEqual(
            (lead.first_name, lead.last_name, lead.email, lead.phone, lead.notes),
            ('Anna', 'Verdi', 'anna@example.com', '+39 333 1234567', 'Sfratto per morosità'))
        self.assertEqual(
            (lead.date, lead.time, lead.slot_count, lead.consultation_type, lead.amount_paid),
            (self.monday, time(10, 0), 2, 'video', 0))
        self.assertIn(lead.payment_method, dict(Appointment.PAYMENT_METHOD_CHOICES))
        self.assertEqual(
            {a.original_filename for a in lead.attachments.all()}, {'contratto.pdf', 'visura.pdf'})
        self.assertEqual(self.paypal.calls, [])
        stripe_session.assert_not_called()

    def test_only_the_studio_is_told(self):
        self.book(files=['contratto.pdf', 'visura.pdf'])

        [email] = mail.outbox
        self.assertEqual(email.to, [STUDIO_INBOX])
        self.assertEqual(email.reply_to, ['anna@example.com'])
        self.assertIn('ricontattare', email.subject)
        for text in (
            'Anna Verdi', 'anna@example.com', '+39 333 1234567', 'Lunedì', '10:00 - 11:00',
            'Videochiamata', 'Sfratto per morosità', 'Allegati: 2', 'il pagamento online è spento',
        ):
            self.assertIn(text, email.body)
        self.assertNotIn('contratto.pdf', email.body)

    def test_invoice_data_reach_the_studio(self):
        """Anche con la sola partita IVA; la nazione da sola è solo il valore già scritto nel modulo."""
        self.book(invoice_vat='it01234567890', invoice_country='Italia')
        self.book(email='luca@example.com', invoice_country='Italia')

        with_data, without = mail.outbox
        self.assertIn('DATI PER LA FATTURA:\n- Nazione: Italia\n- P.IVA / Codice Fiscale: IT01234567890', with_data.body)
        self.assertNotIn('Codice SDI', with_data.body)
        self.assertNotIn('FATTURA', without.body)

    def test_failed_email_changes_nothing_for_the_customer(self):
        refusal = smtplib.SMTPRecipientsRefused({'studio@example.com': (550, b'no')})
        with patch('django.core.mail.EmailMessage.send', side_effect=refusal), \
                self.assertLogs('booking', 'ERROR') as logs:
            self.assert_received(self.book())

        self.assertEqual(Appointment.objects.get().status, 'lead')
        self.assertNotIn('studio@example.com', ''.join(logs.output))

    def test_missing_alert_email_changes_nothing_for_the_customer(self):
        SiteSettingsFactory(alert_email='')

        with self.assertLogs('sld_project', 'ERROR') as logs:
            self.assert_received(self.book())

        self.assertEqual(Appointment.objects.get().status, 'lead')
        self.assertEqual(mail.outbox, [])
        self.assertIn('Impostazioni Studio', logs.output[0])

    def test_lead_does_not_take_the_slot_and_never_expires(self):
        self.book()
        Appointment.objects.update(updated_at=timezone.now() - timedelta(days=30))

        self.assertIn(time(10, 0), Appointment.get_available_slots(self.monday))
        self.assert_received(self.book(first_name='Luca', email='luca@example.com'))

        self.assertEqual(Appointment.objects.filter(status='lead').count(), 2)

    def test_mistakes_in_the_form_are_explained(self):
        for fields, text, wrong in (
            ({'phone': '+39 333 1234567 oppure 0832 123456'}, 'Telefono: ', 'phone'),
            ({'email': 'anna@example'}, 'Email: ', 'email'),
            ({'email': 'anna@example.com\nBcc: altri@example.com'}, 'Email: ', 'email'),
            ({'first_name': ''}, 'Nome: ', 'first_name'),
            ({'attachments': [SimpleUploadedFile('virus.exe', b'MZ')]}, 'virus.exe', 'attachments'),
            ({'time': '20:00'}, 'Lo slot delle 20:00 non è disponibile', 'time'),
        ):
            with self.subTest(text=text):
                response = self.book(**fields)

                self.assert_refused(response, text)
                # La pagina scrive la spiegazione accanto a questo campo
                self.assertEqual(response.json()['field'], wrong)

    def test_taken_slot(self):
        AppointmentFactory(date=self.monday, time=time(10, 30), confirmed=True)

        response = self.book()

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Appointment.objects.filter(status='lead').exists())

    def test_requests_are_rate_limited(self):
        self.client.defaults['HTTP_X_REAL_IP'] = '203.0.113.7'  # lo aggiunge nginx
        with override_settings(RATELIMIT_ENABLE=True), patch('django_ratelimit.core.time') as window:
            window.time.return_value = clock.time()
            answers = [self.book(email=f'c{n}@example.com').status_code for n in range(12)]

        self.assertEqual(answers, [200] * 10 + [429] * 2)
        self.assertEqual(Appointment.objects.count(), 10)


@payments_off
class RepeatedRequestTest(LeadTestCase):

    def lead(self):
        return Appointment.objects.get(status='lead')

    def files(self):
        """Allegati del lead, verificando che su disco non resti altro."""
        attachments = AppointmentAttachment.objects.filter(appointment=self.lead())
        self.assertEqual({a.file.name for a in attachments}, self.on_disk() - self.others)
        return sorted(a.original_filename for a in attachments)

    def on_disk(self):
        storage = AppointmentAttachment._meta.get_field('file').storage
        try:
            folders = storage.listdir('appointments')[0]
        except FileNotFoundError:  # nessun allegato finora
            return set()
        return {f'appointments/{folder}/{name}' for folder in folders
                for name in storage.listdir(f'appointments/{folder}')[1]}

    def book(self, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            response = super().book(**kwargs)
        self.assert_received(response)

    def setUp(self):
        super().setUp()
        self.others = self.on_disk()  # lasciati da altri test

    def test_insisting_customer_is_one_lead(self):
        for _ in range(36):
            self.book(files=['contratto.pdf'])

        self.assertEqual(self.files(), ['contratto.pdf'])
        self.assertEqual(self.lead().notes, 'Sfratto per morosità')
        self.assertEqual(len(mail.outbox), 1)

    def test_different_data_are_added_and_never_replace_the_first(self):
        """
        Chi conosce email, giorno e ora di un cliente può inviare il modulo al suo posto:
        lo studio deve continuare a vedere il telefono del cliente vero.
        """
        self.book(files=['contratto.pdf', 'visura.pdf'])
        first = self.lead().pk

        self.book(files=['visura.pdf', 'foto.jpg.pdf'], email='Anna@Example.com', first_name='Luca',
                  phone='+39 333 7654321', consultation_type='in_person', notes='È urgente',
                  invoice_name='Verdi Srl')

        lead = self.lead()
        self.assertEqual(lead.pk, first)
        self.assertEqual(
            (lead.first_name, lead.phone, lead.consultation_type),
            ('Anna', '+39 333 1234567', 'video'))
        self.assertEqual(lead.invoice_name, 'Verdi Srl')  # era vuoto
        self.assertTrue(lead.notes.startswith('Sfratto per morosità\n\n'))
        for text in ('Nuova richiesta', 'Nome: Luca', 'Telefono: +39 333 7654321',
                     'Tipo consulenza: In presenza', 'Intestatario: Verdi Srl', 'Allegati: foto.jpg.pdf',
                     'È urgente'):
            self.assertIn(text, lead.notes)
        self.assertNotIn('Cognome', lead.notes)
        self.assertEqual(self.files(), ['contratto.pdf', 'foto.jpg.pdf', 'visura.pdf'])

        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('aggiornata', mail.outbox[1].subject)
        self.assertIn('Telefono: +39 333 7654321', mail.outbox[1].body)

    def test_same_name_with_another_content_keeps_both_files(self):
        self.book(files=['contratto.pdf'])
        self.book(attachments=[SimpleUploadedFile('contratto.pdf', PDF_BYTES + b'altro')])

        self.assertEqual(self.files(), ['contratto.pdf', 'contratto.pdf'])

    def test_studio_is_told_again_if_the_first_email_failed(self):
        with patch('django.core.mail.EmailMessage.send', side_effect=ConnectionRefusedError), \
                self.assertLogs('booking', 'ERROR'):
            self.book()
        self.assertIsNone(self.lead().studio_notified_at)

        self.book()

        self.assertEqual(len(mail.outbox), 1)
        self.assertIsNotNone(self.lead().studio_notified_at)

    def test_missed_alerts_leave_with_the_next_request(self):
        with patch('django.core.mail.EmailMessage.send', side_effect=ConnectionRefusedError), \
                self.assertLogs('booking', 'ERROR'):
            self.book()

        self.book(email='luca@example.com', first_name='Luca')

        self.assertEqual({m.reply_to[0] for m in mail.outbox}, {'anna@example.com', 'luca@example.com'})
        self.assertFalse(Appointment.objects.filter(studio_notified_at=None).exists())

    def test_another_time_is_another_lead(self):
        self.book()
        self.book(time='11:00')

        self.assertEqual(Appointment.objects.filter(status='lead').count(), 2)
        self.assertEqual(len(mail.outbox), 2)

    def test_paid_lead_is_left_alone(self):
        """L'avviso di una richiesta ripetuta dice che il cliente non ha pagato nulla."""
        paid = AppointmentFactory(date=self.monday, lead=True, email='anna@example.com', amount_paid=60)

        self.book()

        self.assertEqual(Appointment.objects.filter(status='lead').exclude(pk=paid.pk).count(), 1)
        self.assertEqual(Appointment.objects.get(pk=paid.pk).notes, paid.notes)


@payments_off
class FloodTest(LeadTestCase):
    """Tante richieste insieme: nessuna si perde, la casella dello studio non si riempie."""

    def setUp(self):
        super().setUp()
        self.set_clock(timezone.now())

    def set_clock(self, now):
        clock = patch('django.utils.timezone.now', return_value=now)
        clock.start()
        self.addCleanup(clock.stop)

    def waiting(self):
        """Richieste salvate di cui lo studio non ha ancora l'avviso."""
        return Appointment.objects.filter(status='lead', studio_notified_at=None).count()

    def test_alerts_stop_and_leave_later(self):
        for n in range(15):
            self.assert_received(self.book(email=f'c{n}@example.com'))

        self.assertEqual(Appointment.objects.filter(status='lead').count(), 15)
        self.assertEqual((len(mail.outbox), self.waiting()), (10, 5))
        *others, last = mail.outbox
        self.assertIn('molte richieste', last.body)
        self.assertNotIn('molte richieste', ''.join(email.body for email in others))

        mail.outbox.clear()
        self.set_clock(timezone.now() + timedelta(hours=1))
        self.book(email='vero@example.com')

        self.assertEqual(
            [email.reply_to for email in mail.outbox],
            [['vero@example.com'], ['c10@example.com'], ['c11@example.com'], ['c12@example.com']])
        self.assertEqual(self.waiting(), 2)

    def test_same_request_with_ever_different_notes(self):
        for n in range(15):
            self.assert_received(self.book(notes=f'nota {n}.'))

        self.assertEqual(len(mail.outbox), 10)
        [lead] = Appointment.objects.all()
        for n in range(15):
            self.assertIn(f'nota {n}.', lead.notes)
        self.assertEqual(self.waiting(), 1)


class PaymentMethodTest(LeadTestCase):
    """PayPal acceso, Stripe spento."""

    def test_method_off_or_unknown(self):
        for method in ('stripe', 'deferred', 'bonifico', ''):
            with self.subTest(method=method):
                self.assert_refused(
                    self.book(payment_method=method), 'Il metodo di pagamento scelto non è disponibile')

    def test_real_booking_leaves_the_lead_alone(self):
        """Il lead resta: se il cliente non completa il pagamento, i suoi dati non si perdono."""
        lead = AppointmentFactory(date=self.monday, status='lead', email='anna@example.com')

        response = self.book(payment_method='paypal')

        self.assertIn('paypal.com', response.json()['url'])
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'lead')
        self.assertEqual(Appointment.objects.filter(status='pending').count(), 1)


class ReceivedPageTest(LeadTestCase):

    def contacts(self, response):
        content = response.content.decode()
        return re.search(r'<div id="recapiti-studio".*?</div>', content, re.S).group()

    def studio(self, **fields):
        studio = SiteSettings.get_current()
        for name, value in fields.items():
            setattr(studio, name, value)
        studio.save()

    def test_says_what_happened(self):
        response = self.client.get(RECEIVED_URL)

        for text in ('Abbiamo ricevuto la tua richiesta', 'non ti è stato addebitato nulla',
                     'non è ancora confermato', 'lo studio ti ricontatterà'):
            self.assertContains(response, text)

    def test_button_uses_the_text_colour_of_the_other_buttons(self):
        """Sull'accento va il bianco di Impostazioni Studio, l'unico di cui si controlla il contrasto."""
        page = self.client.get(RECEIVED_URL).content.decode()

        buttons = [classes.split() for classes in re.findall(r'<a [^>]*class="([^"]*)"', page)
                   if 'bg-brand-accent' in classes.split()]
        self.assertTrue(buttons)
        for classes in buttons:
            self.assertIn('text-brand-white', classes)
            self.assertNotIn('text-white', classes)

    def test_studio_contacts(self):
        self.studio(phone='+39 0832 123456', email='studio@example.com')

        box = self.contacts(self.client.get(RECEIVED_URL))

        self.assertIn('href="tel:+390832123456"', box)
        self.assertIn('href="mailto:studio@example.com"', box)
        self.assertNotIn('/contatti/', box)

    def test_missing_contacts_are_never_replaced_by_placeholders(self):
        self.studio(phone='', mobile_phone='', email='')

        box = self.contacts(self.client.get(RECEIVED_URL))

        self.assertNotIn('tel:', box)
        self.assertNotIn('mailto:', box)
        self.assertIn('href="/contatti/"', box)


@payments_off
class PaymentLinkOffTest(LeadTestCase):

    def test_customer_is_told_to_call(self):
        appointment = AppointmentFactory(paypal_pending=True)
        link = appointment.get_payment_link_url()

        for response in (self.client.get(link), self.client.post(link)):
            self.assertContains(response, 'il pagamento online non è disponibile')
            self.assertContains(response, 'id="recapiti-studio"')
            self.assertNotContains(response, 'LINK NON VALIDO')
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, 'pending')
        self.assertEqual(self.paypal.calls, [])


class PaymentLinkMethodTest(LeadTestCase):
    """PayPal acceso, Stripe spento."""

    def test_link_offers_only_what_is_on(self):
        link = AppointmentFactory(stripe_pending=True).get_payment_link_url()

        page = self.client.get(link)

        self.assertContains(page, 'Paga con PayPal')
        self.assertNotContains(page, 'Paga con Carta')
        self.assertIn('paypal.com', self.client.post(link, {'payment_method': 'paypal'})['Location'])

    def test_method_turned_off_while_the_page_was_open(self):
        link = AppointmentFactory(stripe_pending=True).get_payment_link_url()

        response = self.client.post(link, {'payment_method': 'stripe'})

        self.assertContains(response, 'il pagamento online non è disponibile')

    def test_lead_cannot_be_paid(self):
        lead = AppointmentFactory(status='lead', payment_token='vecchio-link')

        for response in (self.client.get(lead.get_payment_link_url()),
                         self.client.post(lead.get_payment_link_url())):
            self.assertContains(response, 'LINK NON VALIDO')
        self.assertEqual(self.paypal.calls, [])

    def test_order_opened_before_becoming_a_lead_is_not_collected(self):
        lead = AppointmentFactory(paypal_pending=True, status='lead')
        self.paypal.add_order(lead)

        response = self.return_from_paypal(lead)

        self.assertEqual(self.paypal.captures, [])
        self.assert_not_confirmed(lead, response, status='lead')


class StudioTest(LeadTestCase):

    def setUp(self):
        super().setUp()
        self.client.force_login(
            get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))
        self.lead = AppointmentFactory(date=self.monday, status='lead', first_name='Anna')

    def save_as(self, status):
        fields = {name: getattr(self.lead, name) for name in (
            'first_name', 'last_name', 'email', 'phone', 'notes', 'date', 'time', 'slot_count',
            'consultation_type', 'payment_method', 'amount_paid', 'invoice_country')}
        return self.client.post(
            reverse('wagtailsnippets_booking_appointment:edit', args=[self.lead.pk]), {
                **fields, 'status': status,
                'attachments-TOTAL_FORMS': 0, 'attachments-INITIAL_FORMS': 0,
            })

    def send_link(self, method='paypal'):
        response = self.client.post(
            reverse('booking_send_payment_link', args=[self.lead.pk]),
            {'payment_method': method, 'expected_result': 3, 'captcha_result': 3}, follow=True)
        self.lead.refresh_from_db()
        return response

    def test_list_can_be_filtered(self):
        AppointmentFactory(first_name='Confermata', confirmed=True)

        response = self.client.get(
            reverse('wagtailsnippets_booking_appointment:list'), {'status': 'lead'})

        [row] = re.findall(r'<tr[^>]*>(?:(?!</tr>).)*Anna.*?</tr>', response.content.decode(), re.S)
        self.assertIn('Da ricontattare', row)
        self.assertNotContains(response, 'Confermata')

    def test_calendar_does_not_show_a_lead_as_a_booking(self):
        response = self.client.get(reverse('booking_calendar'))

        [event] = response.context['upcoming_events']
        self.assertEqual((event['type'], event['type_label']), ('lead', 'Da ricontattare'))
        self.assertIn('"eventType": "lead"', response.context['calendar_events_json'])

    def test_studio_confirms_a_lead(self):
        self.assertEqual(self.save_as('confirmed').status_code, 302)

        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'confirmed')
        self.assertNotIn(time(10, 0), Appointment.get_available_slots(self.monday))

    def test_taken_slot_is_explained(self):
        AppointmentFactory(date=self.monday, confirmed=True)

        self.assertContains(
            self.save_as('confirmed'), 'Questo orario è già occupato da un&#x27;altra prenotazione.')
        [message] = self.send_link().context['messages']
        self.assertIn("Questo orario è già occupato da un'altra prenotazione.", str(message))

        self.assertEqual(self.lead.status, 'lead')
        self.assertEqual(mail.outbox, [])

    def test_payment_link_books_the_slot(self):
        abandoned = AppointmentFactory(date=self.monday, paypal_pending=True)
        Appointment.objects.filter(pk=abandoned.pk).update(updated_at=timezone.now() - timedelta(hours=1))

        self.send_link()

        self.assertEqual((self.lead.status, self.lead.payment_method), ('pending', 'paypal'))
        self.assertNotIn(time(10, 0), Appointment.get_available_slots(self.monday))
        [email] = mail.outbox
        self.assertEqual(email.to, [self.lead.email])
        self.assertIn('paypal.com', self.client.post(self.lead.get_payment_link_url())['Location'])

    def test_lead_stays_a_lead_if_the_link_is_not_sent(self):
        with patch('django.core.mail.EmailMessage.send', side_effect=smtplib.SMTPServerDisconnected):
            self.send_link()

        self.assertEqual(self.lead.status, 'lead')

    def test_only_active_methods_are_offered(self):
        page = self.client.get(reverse('booking_send_payment_link', args=[self.lead.pk]))

        self.assertEqual([value for value, _ in page.context['payment_methods']], ['paypal'])
        self.assertContains(self.send_link('stripe'), 'metodo di pagamento attivo')
        self.assertEqual(mail.outbox, [])

    @payments_off
    def test_studio_knows_why_the_link_cannot_be_sent(self):
        url = reverse('booking_send_payment_link', args=[self.lead.pk])

        for response in (self.client.get(url, follow=True), self.send_link()):
            self.assertContains(response, 'Il pagamento online è spento')
        self.lead.refresh_from_db()
        self.assertEqual(self.lead.status, 'lead')
        self.assertEqual(mail.outbox, [])

    def test_bulk_confirmation_skips_leads(self):
        self.client.post(
            reverse('wagtail_bulk_action', args=['booking', 'appointment', 'resend_email'])
            + f'?id={self.lead.pk}')

        self.assertEqual(mail.outbox, [])
