"""
Link di pagamento inviato dallo studio: vale 7 giorni e mai oltre l'inizio
dell'appuntamento. Scaduto, il cliente legge a chi rivolgersi per averne un altro.
"""
import re
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import stripe
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from booking.models import Appointment
from tests.factories import AppointmentFactory
from tests.paypal import LivePaymentTestCase
from tests.stripe import active_stripe


@contextmanager
def sent(**ago):
    """I link creati qui dentro risultano inviati tempo fa."""
    with patch('django.core.signing.time.time', return_value=(timezone.now() - timedelta(**ago)).timestamp()):
        yield


def starting_in(**delay):
    start = timezone.localtime() + timedelta(**delay)
    return {'date': start.date(), 'time': start.time()}


class LinkTestCase(LivePaymentTestCase):

    def both(self, link):
        return self.client.get(link), self.client.post(link)

    def assert_can_pay(self, link):
        page, payment = self.both(link)
        self.assertContains(page, 'COMPLETA IL PAGAMENTO')
        self.assertIn('paypal.com', payment.get('Location', ''))

    def assert_expired(self, link):
        for response in self.both(link):
            self.assertContains(response, 'LINK SCADUTO', status_code=403)
            self.assertContains(response, 'può inviartene uno nuovo', status_code=403)
            self.assertContains(response, 'id="recapiti-studio"', status_code=403)
        self.assertEqual(self.paypal.calls, [])


class ExpiryTest(LinkTestCase):

    def test_seven_days(self):
        appointment = AppointmentFactory()
        with sent(days=8):
            old = appointment.get_payment_link_url()
        with sent(days=6):
            recent = appointment.get_payment_link_url()

        self.assert_expired(old)
        self.assert_can_pay(recent)

    def test_never_after_the_appointment_has_started(self):
        self.assert_can_pay(AppointmentFactory(**starting_in(minutes=5)).get_payment_link_url())
        self.paypal.calls.clear()
        self.assert_expired(AppointmentFactory(**starting_in(minutes=-5)).get_payment_link_url())

    def test_expired_while_the_page_was_open(self):
        appointment = AppointmentFactory()
        with sent(days=8):
            token = parse_qs(urlparse(appointment.get_payment_link_url()).query)['token'][0]

        response = self.client.post(
            reverse('booking:payment_link', args=[appointment.pk]), {'token': token, 'payment_method': 'paypal'})

        self.assertContains(response, 'LINK SCADUTO', status_code=403)

    def test_link_sent_before_this_rule_existed(self):
        """Conteneva solo il codice, senza data: vale come scaduto."""
        appointment = AppointmentFactory(payment_token='hVxkq0b3M8nZ-codice_di_prima')

        self.assert_expired(f'/prenota/pay/{appointment.pk}/?token={appointment.payment_token}')

    def test_paid_booking_is_not_told_that_the_link_expired(self):
        appointment = AppointmentFactory(confirmed=True)
        with sent(days=8):
            link = appointment.get_payment_link_url()

        for response in self.both(link):
            self.assertContains(response, 'è già stato pagato')

    def test_tokens_of_nobody(self):
        appointment = AppointmentFactory()
        appointment.get_payment_link_url()
        never_sent = AppointmentFactory()
        other = AppointmentFactory().get_payment_link_url().split('token=')[1]
        for pk in (appointment.pk, never_sent.pk):
            for token in (other, other[:-1], 'x', '%00', 'è', '::', ''):
                with self.subTest(token=token, sent=pk == appointment.pk):
                    for response in self.both(f'/prenota/pay/{pk}/?token={token}'):
                        self.assertContains(response, 'LINK NON VALIDO', status_code=403)

    def test_button_of_the_page_pays(self):
        """Il modulo porta il token da sé, senza quello dell'indirizzo."""
        page = self.client.get(AppointmentFactory().get_payment_link_url()).content.decode()
        action = re.search(r'<form action="([^"]+)"', page).group(1)
        fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page))

        self.assertIn('paypal.com', self.client.post(action, fields).get('Location', ''))


class StudioTest(LinkTestCase):

    def setUp(self):
        super().setUp()
        self.client.force_login(
            get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))

    def send_link(self, appointment):
        return self.client.post(
            reverse('booking_send_payment_link', args=[appointment.pk]),
            {'payment_method': 'paypal', 'expected_result': 3, 'captcha_result': 3}, follow=True)

    def test_new_link_after_the_old_one_expired(self):
        appointment = AppointmentFactory()
        with sent(days=8):
            old = appointment.get_payment_link_url()

        self.send_link(appointment)

        [email] = mail.outbox
        self.assert_expired(old)
        self.assert_can_pay(re.search(r'http://testserver(\S+)', email.body).group(1))

    def test_everybody_knows_when_it_expires(self):
        in_a_week = timezone.localtime() + timedelta(days=7)
        soon = AppointmentFactory(**starting_in(days=2))
        for appointment, day in ((AppointmentFactory(), in_a_week.date()), (soon, soon.date)):
            with self.subTest(day=day):
                mail.outbox.clear()

                response = self.send_link(appointment)

                self.assertContains(response, f'valido fino al {day:%d/%m/%Y}')
                [email] = mail.outbox
                self.assertRegex(email.body, rf'Il link scade \w+ {day.day} \w+ {day.year} alle \d\d:\d\d')
                self.assertNotIn('24 ore', email.body)

    def test_link_is_not_sent_for_a_past_appointment(self):
        appointment = AppointmentFactory(**starting_in(days=-1))

        self.assertContains(self.send_link(appointment), 'è già passato')

        self.assertEqual(mail.outbox, [])
        appointment.refresh_from_db()
        self.assertEqual(appointment.payment_token, '')


@active_stripe
class CardLinkTest(LinkTestCase):

    def test_link_opens_the_stripe_page(self):
        appointment = AppointmentFactory(payment_method='stripe')
        session = stripe.checkout.Session.construct_from(
            {'id': 'cs_test_1', 'url': 'https://checkout.stripe.com/x', 'payment_intent': None}, 'sk_test')

        with patch('stripe.checkout.Session.create', return_value=session) as create:
            response = self.client.post(appointment.get_payment_link_url())

        self.assertEqual(response.get('Location'), 'https://checkout.stripe.com/x')
        self.assertEqual(create.call_args.kwargs['customer_email'], appointment.email)
        self.assertEqual(Appointment.objects.get().status, 'pending')
