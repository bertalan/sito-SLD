"""
Testi scritti dal cliente o dai fornitori di pagamento, come li vede lo studio.

L'admin di Wagtail mostra i messaggi senza escape: se un testo viene da fuori
tocca al sito renderlo innocuo.
"""
import json
import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from tests.factories import AppointmentFactory
from tests.paypal import LivePaymentTestCase

TAG = '<img/src=x>'
CAPTCHA = {'expected_result': 3, 'captcha_result': 3}


class StudioCase(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        self.client.force_login(
            get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))


class MessagesTest(StudioCase):

    def refund(self, result):
        appointment = AppointmentFactory(cancelled_paid=True)
        with patch('booking.payment_service.refund_payment', return_value=result):
            return self.client.post(reverse('booking_refund', args=[appointment.pk]), CAPTCHA, follow=True)

    def test_refund_error(self):
        response = self.refund({'success': False, 'error': f'Rimborso fallito: {TAG}'})

        self.assertContains(response, 'Errore nel rimborso: Rimborso fallito: &lt;img/src=x&gt;')
        self.assertNotContains(response, TAG)

    def test_refund_number(self):
        response = self.refund({'success': True, 'refund_id': TAG})

        self.assertContains(response, 'ID: &lt;img/src=x&gt;')
        self.assertNotContains(response, TAG)

    def test_address_the_link_was_sent_to(self):
        """Fra virgolette un indirizzo email valido può contenere qualsiasi segno."""
        appointment = AppointmentFactory(email=f'"{TAG}"@example.com')

        response = self.client.post(
            reverse('booking_send_payment_link', args=[appointment.pk]), {'payment_method': 'paypal', **CAPTCHA},
            follow=True)

        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(response, 'Link di pagamento inviato a &quot;&lt;img/src=x&gt;&quot;@example.com')
        self.assertNotContains(response, TAG)


class CalendarFileTest(StudioCase):

    def file_name(self, **names):
        appointment = AppointmentFactory(**names)
        response = self.client.get(reverse('booking_download_ics', args=[appointment.pk]))
        self.assertEqual(response.status_code, 200)
        return response['Content-Disposition'].replace(str(appointment.date), 'DATA')

    def test_name(self):
        for name, expected in (
            ('Anna', 'attachment; filename="appuntamento_DATA_Anna_Verdi.ics"'),
            ('Anna\r\nMaria', 'attachment; filename="appuntamento_DATA_Anna Maria_Verdi.ics"'),
            ('Anna "Nina"', r'attachment; filename="appuntamento_DATA_Anna \"Nina\"_Verdi.ics"'),
            ('Niccolò', "attachment; filename*=utf-8''appuntamento_DATA_Niccol%C3%B2_Verdi.ics"),
        ):
            with self.subTest(name):
                self.assertEqual(self.file_name(first_name=name), expected)


class CalendarPageTest(StudioCase):

    def page(self, **fields):
        AppointmentFactory(date=timezone.localdate() + timedelta(days=7), **fields)
        return self.client.get(reverse('booking_calendar')).content.decode()

    def events(self, page):
        """Gli eventi come li riceve il calendario: le sequenze \\uXXXX di JavaScript valgono anche in JSON."""
        text = re.search(r"const events = JSON.parse\('(.*?)'\);", page).group(1)
        return json.loads(json.loads(f'"{text}"'))

    def test_name_cannot_close_the_script(self):
        name = '</script><script>alert(1)</script>'

        page = self.page(first_name=name)

        self.assertNotIn('<script>alert(1)', page)
        self.assertEqual(self.events(page)[0]['title'], f'{name} Verdi')

    def test_event_lasts_as_long_as_the_booking(self):
        [event] = self.events(self.page(slot_count=3))

        self.assertEqual((event['start'][11:16], event['end'][11:16]), ('10:00', '11:30'))
