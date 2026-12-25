"""
Il calendario Google dello studio. L'indirizzo iCal è segreto: chi lo conosce legge
tutti gli appuntamenti. Se Google non risponde valgono gli ultimi eventi scaricati.
"""
from datetime import datetime, time, timedelta
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from booking.google_calendar import fetch_calendar_events, sync_google_calendar_events
from booking.middleware import sync_google_calendar_in_background
from booking.models import Appointment, GoogleCalendarEvent
from tests.factories import FREE_MONDAY, AvailabilityRuleFactory
from tests.unit.booking.test_leads import LeadTestCase, payments_off

SECRET = 'private-0123456789abcdef'
ICAL_URL = f'https://calendar.google.com/calendar/ical/studio/{SECRET}/basic.ics'


def refused(request, **kwargs):
    """La risposta che Google dà quando l'indirizzo segreto è stato cambiato."""
    response = requests.Response()
    response.status_code, response.reason = 404, 'Not Found'
    response.url, response.request = request.url, request
    return response


@override_settings(GOOGLE_CALENDAR_ICAL_URL=ICAL_URL)
class SecretAddressTest(TestCase):

    def setUp(self):
        cache.clear()

    def test_errors_never_show_the_address(self):
        for failure, clue in (
            (refused, 'HTTPError 404'),
            (requests.ConnectionError(f'Max retries exceeded with url: {ICAL_URL}'), 'ConnectionError'),
        ):
            with self.subTest(clue), patch('requests.adapters.HTTPAdapter.send', side_effect=failure), \
                    self.assertLogs('booking', 'DEBUG') as logs:
                sync_google_calendar_events(force=True)

            self.assertNotIn(SECRET, ' '.join(logs.output))
            self.assertIn(clue, ' '.join(logs.output))

    def test_errors_in_the_background_never_show_the_address(self):
        with patch('booking.google_calendar.sync_google_calendar_events', side_effect=ValueError(ICAL_URL)), \
                patch('threading.Thread.start', lambda thread: thread.run()), \
                self.assertLogs('booking', 'DEBUG') as logs:
            sync_google_calendar_in_background()

        self.assertNotIn(SECRET, ' '.join(logs.output))
        self.assertIn('ValueError', ' '.join(logs.output))


@payments_off
@override_settings(GOOGLE_CALENDAR_ICAL_URL=ICAL_URL)
class SilentGoogleTest(LeadTestCase):

    def setUp(self):
        super().setUp()
        cache.set('google_calendar_sync_in_progress', True)  # qui niente sincronizzazione in background
        start = timezone.make_aware(datetime.combine(self.monday, time(10, 0)))
        GoogleCalendarEvent.objects.create(
            google_uid='uno', summary='App Rossi', start_datetime=start, end_datetime=start + timedelta(minutes=30),
            synced_at=timezone.now())
        silence = patch('requests.get', side_effect=requests.ReadTimeout('Read timed out.'))
        self.google = silence.start()
        self.addCleanup(silence.stop)

    def longest_wait(self):
        timeout = self.google.call_args.kwargs['timeout']
        return sum(timeout) if isinstance(timeout, tuple) else 2 * timeout  # collegamento e risposta

    def test_customer_waits_little_and_the_last_known_events_still_count(self):
        self.assert_received(self.book(time='11:00'))
        self.assertEqual(self.google.call_count, 1)
        self.assertLessEqual(self.longest_wait(), 10)

        self.assertEqual(self.book(time='10:00').status_code, 400)
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(self.google.call_count, 1)  # per un po' non si aspetta di nuovo

    def test_nobody_waits_for_the_background_update(self):
        """Con un calendario lento è l'unico che riesce a tenere aggiornati gli eventi."""
        with patch('threading.Thread.start', lambda thread: thread.run()):
            sync_google_calendar_in_background()

        self.assertGreaterEqual(self.longest_wait(), 30)


class BusyTimesTest(TestCase):
    """Un impegno toglie tutti gli orari che tocca, qualunque sia la durata degli slot."""

    def setUp(self):
        cache.set('google_calendar_last_sync', True)  # niente rete
        self.addCleanup(cache.clear)

    def free(self, opening, closing, *event):
        AvailabilityRuleFactory(start_time=opening, end_time=closing)
        start, end = (timezone.make_aware(datetime.combine(FREE_MONDAY, moment)) for moment in event)
        GoogleCalendarEvent.objects.create(
            google_uid='uno', summary='App Rossi', start_datetime=start, end_datetime=end, synced_at=timezone.now())
        return [f'{slot:%H:%M}' for slot in Appointment.get_available_slots(FREE_MONDAY)]

    @override_settings(BOOKING_SLOT_DURATION=45)
    def test_slots_of_another_length(self):
        self.assertEqual(self.free(time(9), time(12), time(10), time(10, 30)), ['09:00', '10:30', '11:15'])

    def test_opening_time_off_the_half_hour(self):
        self.assertEqual(self.free(time(9, 15), time(11, 15), time(10), time(10, 30)), ['09:15', '10:45'])

    def test_event_across_midnight(self):
        AvailabilityRuleFactory(start_time=time(9), end_time=time(10, 30))
        end = timezone.make_aware(datetime.combine(FREE_MONDAY, time(9, 40)))
        GoogleCalendarEvent.objects.create(
            google_uid='uno', summary='App Rossi', start_datetime=end - timedelta(days=1), end_datetime=end,
            synced_at=timezone.now())

        self.assertEqual(Appointment.get_available_slots(FREE_MONDAY), [time(10)])

    @override_settings(GOOGLE_CALENDAR_ICAL_URL=ICAL_URL, BOOKING_SLOT_DURATION=45)
    def test_event_without_end_lasts_one_slot(self):
        ical = ('BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:uno\r\nSUMMARY:App Rossi\r\n'
                'DTSTART:20980106T090000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n')
        with patch('requests.get') as google:
            google.return_value.content = ical.encode()
            [event] = fetch_calendar_events()

        self.assertEqual(event['end'] - event['start'], timedelta(minutes=45))
