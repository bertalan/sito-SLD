"""
Uno slot, una prenotazione: gli stati che lo liberano, i conflitti e le
richieste contemporanee.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext, suppress
from datetime import time, timedelta
from threading import Barrier, BrokenBarrierError
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from booking.models import Appointment
from tests.factories import FREE_MONDAY, AppointmentFactory, AvailabilityRuleFactory
from tests.paypal import LivePaymentMixin, LivePaymentTestCase, live_payments

TAKEN = "L'orario scelto è stato appena occupato. Seleziona un altro orario."


def next_monday():
    today = timezone.localdate()
    return today + timedelta(days=7 - today.weekday())


def booking_data(**fields):
    return {
        'first_name': 'Anna', 'last_name': 'Verdi', 'email': 'anna@example.com',
        'phone': '+39 06 1234567', 'notes': 'Consulenza', 'date': next_monday().isoformat(),
        'time': '10:00', 'payment_method': 'paypal', **fields,
    }


class SlotConstraintTest(TestCase):

    def test_cancelled_bookings_leave_the_slot_free(self):
        AvailabilityRuleFactory()
        for _ in range(2):
            AppointmentFactory(date=FREE_MONDAY, cancelled_paid=True)

        self.assertIn(time(10, 0), Appointment.get_available_slots(FREE_MONDAY))
        AppointmentFactory(date=FREE_MONDAY)

    def test_every_other_status_takes_the_slot(self):
        AvailabilityRuleFactory()
        for status in ('pending', 'confirmed', 'completed'):
            with self.subTest(status=status):
                appointment = AppointmentFactory(date=FREE_MONDAY, status=status)
                self.assertNotIn(time(10, 0), Appointment.get_available_slots(FREE_MONDAY))
                with self.assertRaises(IntegrityError), transaction.atomic():
                    AppointmentFactory(date=FREE_MONDAY)
                appointment.delete()


class OffGridBookingTest(TestCase):
    """Dal pannello si può scegliere un orario a metà tra due slot: li occupa entrambi."""

    def setUp(self):
        AvailabilityRuleFactory(start_time=time(9), end_time=time(12))
        AppointmentFactory(date=FREE_MONDAY, time=time(10, 15))

    def test_customers_cannot_choose_either_slot(self):
        self.assertEqual(Appointment.get_available_slots(FREE_MONDAY),
                         [time(9), time(9, 30), time(11), time(11, 30)])

    def test_the_studio_cannot_add_an_overlapping_booking(self):
        for start, slots, free in ((time(9, 45), 1, True), (time(9, 45), 2, False), (time(10, 30), 1, False),
                                   (time(10, 45), 1, True)):
            with self.subTest(start=start, slots=slots):
                other = AppointmentFactory.build(date=FREE_MONDAY, time=start, slot_count=slots)
                with nullcontext() if free else self.assertRaises(ValidationError):
                    other.clean()


class CheckoutConflictTest(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        AvailabilityRuleFactory()

    def book(self, **fields):
        return self.client.post('/prenota/checkout/', booking_data(**fields), content_type='application/json')

    def test_cancelled_slot_can_be_booked_again(self):
        AppointmentFactory(date=next_monday(), status='cancelled')

        response = self.book()

        self.assertEqual(response.status_code, 200, response.content)

    def test_slot_taken_between_the_check_and_the_booking(self):
        """Chi scrive senza passare dal checkout, ad esempio l'admin."""
        AppointmentFactory(date=next_monday(), status='confirmed')

        with patch.object(Appointment, 'get_available_slots', return_value=[time(10, 0)]):
            response = self.book()

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {'error': TAKEN, 'field': 'time'})
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(self.paypal.calls, [])

    def test_second_half_of_a_long_booking_is_taken(self):
        AppointmentFactory(date=next_monday(), time=time(9, 30), slot_count=2)

        response = self.book()

        self.assertEqual(response.status_code, 400)
        self.assertIn('10:00 non è disponibile', response.json()['error'])


@live_payments
class ConcurrentCheckoutTest(LivePaymentMixin, TransactionTestCase):
    """Richieste davvero contemporanee: servono i blocchi di riga di PostgreSQL."""
    # Il sito predefinito nasce con le migrazioni, che questi test cancellano
    serialized_rollback = True

    @skipUnlessDBFeature('has_select_for_update')
    def test_overlapping_bookings_at_the_same_time(self):
        AvailabilityRuleFactory()
        check = Appointment.get_available_slots

        def book(**fields):
            try:
                return self.client_class().post(
                    '/prenota/checkout/', booking_data(**fields), content_type='application/json')
            finally:
                connection.close()

        for second in ({'time': '10:00'}, {'time': '10:30'}):
            with self.subTest(second=second), ThreadPoolExecutor(2) as pool:
                Appointment.objects.all().delete()
                # Senza una fila, entrambe leggono lo slot libero prima che una lo prenda
                both_checked = Barrier(2, timeout=2)

                def slow_check(date):
                    slots = check(date)
                    with suppress(BrokenBarrierError):
                        both_checked.wait()
                    return slots

                with patch.object(Appointment, 'get_available_slots', side_effect=slow_check):
                    requests = [pool.submit(book, slot_count=2), pool.submit(book, **second)]
                    responses = [request.result(timeout=30) for request in requests]

                self.assertEqual(sorted(r.status_code for r in responses), [200, 400])
                self.assertEqual(Appointment.objects.count(), 1)


class AdminConflictTest(TestCase):

    def setUp(self):
        admin = get_user_model().objects.create_superuser('admin', 'admin@example.com', 'x')
        self.client.force_login(admin)

    def save_as(self, appointment, status):
        fields = {name: getattr(appointment, name) for name in (
            'first_name', 'last_name', 'email', 'phone', 'notes', 'date', 'time', 'slot_count',
            'consultation_type', 'payment_method', 'amount_paid', 'invoice_country')}
        return self.client.post(
            reverse('wagtailsnippets_booking_appointment:edit', args=[appointment.pk]), {
                **fields, 'status': status,
                'attachments-TOTAL_FORMS': 0, 'attachments-INITIAL_FORMS': 0,
            })

    def test_reopening_a_cancelled_booking(self):
        cancelled = AppointmentFactory(date=FREE_MONDAY, status='cancelled')

        response = self.save_as(cancelled, 'confirmed')

        self.assertEqual(response.status_code, 302, getattr(response, 'context', None))
        cancelled.refresh_from_db()
        self.assertEqual(cancelled.status, 'confirmed')

    def test_reopening_on_a_taken_slot_is_explained(self):
        cancelled = AppointmentFactory(date=FREE_MONDAY, status='cancelled')
        for start, slots in ((time(10, 0), 1), (time(9, 30), 2)):
            with self.subTest(start=start):
                other = AppointmentFactory(date=FREE_MONDAY, time=start, slot_count=slots)

                response = self.save_as(cancelled, 'confirmed')

                self.assertContains(
                    response, 'Questo orario è già occupato da un&#x27;altra prenotazione.', count=1)
                cancelled.refresh_from_db()
                self.assertEqual(cancelled.status, 'cancelled')
                other.delete()
