"""
Le prenotazioni nel pannello: schede, calendario, email, rimborsi e link di pagamento.
"""
from datetime import timedelta
from unittest.mock import patch

import stripe
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from icalendar import Calendar

from booking.models import Appointment, AvailabilityRule, BlockedDate, GoogleCalendarEvent
from tests.factories import (
    FREE_MONDAY,
    PDF_BYTES,
    AppointmentFactory,
    AvailabilityRuleFactory,
    SiteSettingsFactory,
)
from tests.panel import PanelMixin
from tests.paypal import LivePaymentTestCase
from tests.stripe import active_stripe

ADD = 'wagtailsnippets_booking_appointment:add'
EDIT = 'wagtailsnippets_booking_appointment:edit'
LIST = 'wagtailsnippets_booking_appointment:list'
HISTORY = 'wagtailsnippets_booking_appointment:history'


def edit_url(appointment):
    return reverse(EDIT, args=[appointment.pk])


class AppointmentFormTest(PanelMixin, LivePaymentTestCase):

    NEW = {
        'first_name': 'Carla', 'last_name': 'Neri', 'email': 'carla@example.com', 'phone': '+39 0832 222222',
        'notes': 'Ha telefonato', 'date': '2098-01-06', 'time': '10:30', 'slot_count': '2',
    }

    def test_create(self):
        page = self.fill(self.open(reverse(ADD)), 'first_name', **self.NEW, status='confirmed')

        booking = Appointment.objects.get()
        self.assertEqual(page.rows(EDIT), [booking.pk])
        self.assertEqual((booking.last_name, f'{booking.date} {booking.time}', booking.slot_count, booking.status),
                         ('Neri', '2098-01-06 10:30:00', 2, 'confirmed'))

    def test_booking_waiting_for_payment_does_not_expire(self):
        """Quella creata dallo studio non libera l'orario dopo mezz'ora."""
        self.fill(self.open(reverse(ADD)), 'first_name', **self.NEW)

        booking = Appointment.objects.get()
        self.assertEqual(booking.status, 'pending')
        self.assertTrue(booking.payment_token)

    def test_edit_changes_only_what_was_edited(self):
        booking = AppointmentFactory(confirmed=True, video=True, invoice_name='Verdi Srl', slot_count=2)

        self.fill(self.open(edit_url(booking)), 'first_name', notes='Porta i documenti')

        self.assertEqual(Appointment.objects.get().notes, 'Porta i documenti')
        for name in ('first_name', 'date', 'time', 'slot_count', 'status', 'amount_paid', 'videocall_code',
                     'paypal_payment_id', 'invoice_name'):
            with self.subTest(name):
                self.assertEqual(getattr(Appointment.objects.get(), name), getattr(booking, name))

    def test_missing_name_is_explained(self):
        page = self.fill(self.open(reverse(ADD)), 'first_name', **{**self.NEW, 'last_name': ''})

        self.assertIn('Questo campo è obbligatorio', page.text)
        self.assertFalse(Appointment.objects.exists())

    def test_attachment_added_and_downloaded(self):
        booking = AppointmentFactory(confirmed=True)

        self.fill(self.open(edit_url(booking)), 'first_name', **{
            'attachments-TOTAL_FORMS': '1', 'attachments-0-id': '',
            'attachments-0-file': SimpleUploadedFile('atto.pdf', PDF_BYTES, 'application/pdf')})

        file = booking.attachments.get().file
        self.assertIn(file.url, [href for _, href in self.open(edit_url(booking)).links])
        self.assertEqual(b''.join(self.client.get(file.url).streaming_content), PDF_BYTES)

    def test_panels_explain_the_payment_actions(self):
        page = self.open(edit_url(AppointmentFactory()))

        for text in ('Dati Cliente', 'Calcolo Prezzo', 'Azioni disponibili nel menu', 'Dati Fatturazione',
                     "Slot consecutivi, di 30 minuti l'uno"):
            self.assertIn(text, page.text)
        self.assertNotIn('€60', page.text)  # il prezzo si cambia in Impostazioni Studio


class AvailabilityTest(PanelMixin, TestCase):
    """Regole e date bloccate salvate dal pannello cambiano gli orari liberi."""

    def test_rule(self):
        url = reverse('wagtailsnippets_booking_availabilityrule:add')
        page = self.fill(self.open(url), 'weekday', name='Mattina', weekday='0', start_time='09:00', end_time='10:00')

        self.assertEqual(page.rows('wagtailsnippets_booking_availabilityrule:edit'),
                         [AvailabilityRule.objects.get().pk])
        self.assertEqual([f'{slot:%H:%M}' for slot in Appointment.get_available_slots(FREE_MONDAY)],
                         ['09:00', '09:30'])

    def test_blocked_date(self):
        AvailabilityRuleFactory()
        self.assertTrue(Appointment.get_available_slots(FREE_MONDAY))

        self.fill(self.open(reverse('wagtailsnippets_booking_blockeddate:add')), 'reason',
                  date=FREE_MONDAY.isoformat(), reason='Ferie')

        self.assertEqual(BlockedDate.objects.get().reason, 'Ferie')
        self.assertEqual(list(Appointment.get_available_slots(FREE_MONDAY)), [])


@patch('booking.google_calendar.sync_google_calendar_events', return_value=True)
class CalendarTest(PanelMixin, TestCase):

    def setUp(self):
        super().setUp()
        self.start = timezone.localtime().replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=7)
        self.day = {'date': self.start.date()}

    def google_event(self, summary, start):
        return GoogleCalendarEvent.objects.create(
            google_uid=summary, summary=summary, start_datetime=start, end_datetime=start + timedelta(minutes=30),
            synced_at=timezone.now())

    def test_next_appointments(self, _sync):
        AppointmentFactory(**self.day, confirmed=True, first_name='Carla')
        AppointmentFactory(**self.day, lead=True, first_name='Bruno')
        AppointmentFactory(**self.day, time='11:00', first_name='Elena')
        AppointmentFactory(**self.day, cancelled_paid=True, first_name='Dario')
        self.google_event('App Rossi', self.start + timedelta(hours=6))

        text = self.open(reverse('booking_calendar')).text

        day = f'{self.start:%d/%m/%Y}'
        for shown in (f'{day} 10:00 Carla Verdi Online', f'{day} 10:00 Bruno Verdi Da ricontattare',
                      f'{day} 11:00 Elena Verdi Attesa', f'{day} 16:00 Rossi Tel.'):
            self.assertIn(shown, text)
        self.assertNotIn('Dario', text)

    def test_alignment(self, _sync):
        AppointmentFactory(**self.day, confirmed=True, first_name='Carla')
        orphan = AppointmentFactory(**self.day, time='12:00', confirmed=True, first_name='Bruno')
        self.google_event('App Carla', self.start)

        page = self.open(reverse('booking_alignment_check'))

        for shown in ('2 Appuntamenti locali', 'Carla Verdi', 'Bruno Verdi'):
            self.assertIn(shown, page.text)
        links = [href for _, href in page.links]
        self.assertIn(reverse('booking_download_ics', args=[orphan.pk]), links)
        self.assertIn(edit_url(orphan), links)
        deletions = [href for href in links if '/delete/' in href]
        self.assertEqual(deletions, [reverse('wagtailsnippets_booking_appointment:delete', args=[orphan.pk])])

    def test_calendar_file(self, _sync):
        SiteSettingsFactory(address='Piazza Mazzini 72', email='info@bianchi.example.com')
        booking = AppointmentFactory(**self.day, confirmed=True, slot_count=3, notes='Prima riga\nseconda; riga')

        response = self.client.get(reverse('booking_download_ics', args=[booking.pk]))

        self.assertEqual(response['Content-Type'].split(';')[0], 'text/calendar')
        [event] = Calendar.from_ical(response.content).walk('VEVENT')
        self.assertEqual(event['SUMMARY'], 'App Anna Verdi')
        self.assertEqual(event['DTSTART'].dt, self.start)
        self.assertEqual(event['DTEND'].dt - event['DTSTART'].dt, timedelta(minutes=90))
        self.assertEqual(event['LOCATION'], 'Piazza Mazzini 72')
        self.assertEqual(str(event['ORGANIZER']), 'mailto:info@bianchi.example.com')
        for text in (booking.email, 'Prima riga\nseconda; riga', '€180.00', 'Confermato'):
            self.assertIn(text, event['DESCRIPTION'])


class ResendEmailTest(PanelMixin, TestCase):

    def setUp(self):
        super().setUp()
        SiteSettingsFactory()

    def test_from_the_list_to_the_inbox(self):
        """Dalla lista si scelgono due clienti, si conferma e le email partono."""
        chosen = AppointmentFactory.create_batch(2, confirmed=True)
        other = AppointmentFactory(confirmed=True)
        url = self.open(reverse(LIST)).link('Reinvia email').split('?')[0]

        # Gli id e la pagina a cui tornare li aggiunge il JavaScript della lista
        page = self.open(url, {'id': [booking.pk for booking in chosen], 'next': reverse(LIST)})
        for booking in chosen:
            self.assertIn(booking.email, page.text)
        self.assertNotIn(other.email, page.text)
        self.assertEqual(mail.outbox, [])

        page = self.confirm(page)

        self.assertEqual(sorted(page.rows(EDIT)), [booking.pk for booking in (*chosen, other)])
        self.assertEqual({email.to[0] for email in mail.outbox if '@example.com' in email.to[0]},
                         {booking.email for booking in chosen})

    def confirm(self, page):
        button = next(b for b in page.soup.find_all(['button', 'input'], type='submit')
                      if 'Sì, invia email' in (b.get_text() or b.get('value', '')))
        action = button.find_parent('form').get('action') or page.url
        return self.read(self.client.post(action, follow=True))

    def test_only_for_bookings(self):
        for name in ('booking_blockeddate', 'domiciliazioni_domiciliazionisubmission'):
            with self.subTest(name):
                self.assertIsNone(self.open(reverse(f'wagtailsnippets_{name}:list')).link('Reinvia email'))


class PaymentActionsTest(PanelMixin, LivePaymentTestCase):

    def answer(self, page, **changes):
        """Risolve l'operazione di verifica come la legge lo studio e conferma."""
        a, b = page.text.split(' =')[0].rsplit(' ', 3)[-3::2]
        return self.fill(page, 'captcha_result', captcha_result=int(a) + int(b), **changes)

    def test_buttons_follow_the_status(self):
        for fields, link, refund in (
            ({}, True, False), ({'lead': True}, True, False), ({'confirmed': True}, False, False),
            ({'cancelled_paid': True}, False, True), ({'refunded': True}, False, False),
        ):
            with self.subTest(**fields):
                booking = AppointmentFactory(**fields)
                page = self.open(edit_url(booking))
                self.assertEqual(
                    (page.link('Invia Link Pagamento'), page.link('Rimborsa Pagamento')),
                    (reverse('booking_send_payment_link', args=[booking.pk]) if link else None,
                     reverse('booking_refund', args=[booking.pk]) if refund else None))
        new = self.open(reverse(ADD))
        self.assertIsNone(new.link('Invia Link Pagamento') or new.link('Rimborsa Pagamento'))

    def refund(self, booking):
        """Dal pulsante nella scheda alla conferma."""
        page = self.open(self.open(edit_url(booking)).link('Rimborsa Pagamento'))
        self.assertIn('Conferma Rimborso', page.text)
        page = self.answer(page)
        booking.refresh_from_db()
        self.assertIn(f'Rimborso effettuato con successo! ID: {booking.refund_id}', page.text)
        self.assertIsNone(page.link('Rimborsa Pagamento'))
        self.assertIn(f'💰 Rimborso di €60.00 per Anna Verdi (In presenza) - Metodo: '
                      f'{booking.get_payment_method_display()} - ID: {booking.refund_id}',
                      self.open(reverse(HISTORY, args=[booking.pk])).text)
        self.assertEqual([email.to for email in mail.outbox], [[booking.email]])

    def test_paypal_refund(self):
        booking = AppointmentFactory(cancelled_paid=True)
        order = self.paypal.add_order(booking)
        order['purchase_units'][0]['payments'] = {'captures': [{'id': 'CAPTURE1'}]}

        self.refund(booking)

        self.assertEqual(self.paypal.refunds, ['CAPTURE1'])
        self.assertEqual(booking.refund_id, 'REFCAPTURE1')

    @active_stripe
    def test_stripe_refund(self):
        booking = AppointmentFactory(
            stripe_pending=True, status='cancelled', amount_paid=60, stripe_payment_intent_id='pi_1')
        result = stripe.Refund.construct_from({'id': 're_1', 'object': 'refund', 'status': 'succeeded'}, 'sk_test_1')

        with patch('stripe.Refund.create', return_value=result) as create:
            self.refund(booking)

        self.assertEqual(create.call_args.kwargs['payment_intent'], 'pi_1')
        self.assertEqual(booking.refund_id, 're_1')

    def test_wrong_answer_refunds_nothing(self):
        booking = AppointmentFactory(cancelled_paid=True)

        page = self.fill(self.open(reverse('booking_refund', args=[booking.pk])), 'captcha_result', captcha_result='1')

        self.assertIn('Verifica di sicurezza fallita', page.text)
        self.assertEqual(self.paypal.calls, [])

    def test_payment_link(self):
        """Dal pulsante nella scheda alla pagina con cui il cliente paga."""
        booking = AppointmentFactory(lead=True)

        page = self.open(self.open(edit_url(booking)).link('Invia Link Pagamento'))
        page = self.answer(page)

        booking.refresh_from_db()
        self.assertEqual((booking.status, booking.payment_method), ('pending', 'paypal'))
        self.assertIn(f'Link di pagamento inviato a {booking.email}, valido fino al', page.text)
        self.assertIn(f'📧 Link inviato a {booking.email} per Anna Verdi (In presenza) - €60,00 - Metodo: PayPal',
                      self.open(reverse(HISTORY, args=[booking.pk])).text)
        [email] = mail.outbox
        self.assertEqual(email.to, [booking.email])
        link = next(word for word in email.body.split() if '/prenota/' in word and 'token=' in word)
        self.assertContains(self.client_class().get(link), 'Anna')
