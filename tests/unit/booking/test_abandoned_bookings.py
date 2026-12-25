"""
Prenotazioni in attesa di pagamento: quali scadono, liberando lo slot, e quali
lo studio sta tenendo.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from booking.models import Appointment
from tests.factories import FREE_MONDAY, AppointmentFactory, AvailabilityRuleFactory
from tests.paypal import LivePaymentTestCase


def age(appointment, **ago):
    Appointment.objects.filter(pk=appointment.pk).update(updated_at=timezone.now() - timedelta(**ago))


class AvailabilityTest(TestCase):

    def setUp(self):
        AvailabilityRuleFactory()

    def is_free(self):
        slots = self.client.get(f'/prenota/slots/{FREE_MONDAY.isoformat()}/').json()['slots']
        return '10:00' in slots

    def test_abandoned_booking_frees_the_slot_after_half_an_hour(self):
        appointment = AppointmentFactory(date=FREE_MONDAY, paypal_pending=True)

        age(appointment, minutes=29)
        self.assertFalse(self.is_free())
        age(appointment, minutes=31)
        self.assertTrue(self.is_free())

    def test_slot_is_kept_for_money_to_check_and_for_payment_links(self):
        for fields in ({'amount_paid': Decimal('59.99')}, {'payment_token': 'token'}):
            with self.subTest(**fields):
                appointment = AppointmentFactory(date=FREE_MONDAY, paypal_pending=True, **fields)
                age(appointment, days=3)
                self.assertFalse(self.is_free())
                appointment.delete()


class StudioBookingTest(LivePaymentTestCase):
    """Le prenotazioni di cui si occupa lo studio non scadono da sole."""

    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + timedelta(days=8)
        self.day += timedelta(days=self.day.weekday() == 6)  # la domenica è chiusa
        AvailabilityRuleFactory(weekday=self.day.weekday())
        self.appointment = AppointmentFactory(date=self.day, paypal_pending=True)
        self.client.force_login(
            get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x'))

    def book_the_same_slot(self):
        return self.client_class().post('/prenota/checkout/', {
            'first_name': 'Luca', 'last_name': 'Neri', 'email': 'luca@example.com', 'phone': '1',
            'date': self.day.isoformat(), 'time': '10:00', 'payment_method': 'paypal',
        }, content_type='application/json')

    def test_abandoned_booking_does_not_block_the_slot(self):
        age(self.appointment, days=3)

        response = self.book_the_same_slot()

        self.assertEqual(response.status_code, 200, response.content)
        [remaining] = Appointment.objects.all()
        self.assertEqual(remaining.email, 'luca@example.com')

    def test_booking_waiting_for_the_link_is_neither_deleted_nor_resold(self):
        self.client.post(reverse('booking_send_payment_link', args=[self.appointment.pk]), {
            'payment_method': 'paypal', 'expected_result': 3, 'captcha_result': 3})
        self.assertEqual([email.to for email in mail.outbox], [[self.appointment.email]])
        age(self.appointment, days=3)

        self.checkout('paypal')  # un altro cliente, un altro giorno
        self.assertEqual(self.book_the_same_slot().status_code, 400)

        self.appointment.refresh_from_db()
        paid = self.client.post(self.appointment.get_payment_link_url())
        self.assertIn('paypal.com', paid['Location'])

    def test_booking_saved_by_the_studio_before_sending_the_link(self):
        fields = {name: getattr(self.appointment, name) for name in (
            'first_name', 'last_name', 'email', 'phone', 'notes', 'date', 'time', 'slot_count',
            'consultation_type', 'status', 'payment_method', 'amount_paid', 'invoice_country')}
        forms = {'attachments-TOTAL_FORMS': 0, 'attachments-INITIAL_FORMS': 0}
        for url in (
            reverse('wagtailsnippets_booking_appointment:edit', args=[self.appointment.pk]),
            reverse('wagtailsnippets_booking_appointment:add'),
        ):
            with self.subTest(url=url):
                response = self.client.post(url, {**fields, **forms})
                self.assertEqual(response.status_code, 302)
                saved = Appointment.objects.latest('pk')
                age(saved, days=3)

                self.checkout('paypal')

                self.assertTrue(Appointment.objects.filter(pk=saved.pk).exists())
                Appointment.objects.all().delete()

    def test_lead_put_on_hold_from_the_django_admin(self):
        """/django-admin/ è un'altra strada per salvare: la stessa regola vale anche lì."""
        lead = AppointmentFactory(lead=True)
        fields = {f.name: getattr(lead, f.name) for f in lead._meta.fields
                  if f.editable and getattr(lead, f.name) not in (None, '')}

        response = self.client.post(
            reverse('admin:booking_appointment_change', args=[lead.pk]), {**fields, 'status': 'pending'})

        self.assertEqual(response.status_code, 302, getattr(response, 'context', None) and response.context['errors'])
        age(lead, days=3)
        self.checkout('paypal')
        self.assertTrue(Appointment.objects.filter(pk=lead.pk, status='pending').exists())
