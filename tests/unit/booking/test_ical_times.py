"""Gli orari degli inviti e del calendario Google, con l'ora solare e con quella legale."""
import re
import warnings
from datetime import date, datetime, time, timezone
from unittest.mock import Mock, patch

from django.test import TestCase, override_settings

from booking.google_calendar import fetch_calendar_events
from booking.ical import generate_ical
from domiciliazioni.ical import generate_domiciliazione_ical
from tests.factories import AppointmentFactory, DomiciliazioniSubmissionFactory

WINTER, SUMMER = date(2098, 1, 13), date(2098, 7, 15)

FEED = """BEGIN:VCALENDAR
PRODID:-//Google Inc//Google Calendar 70.9054//EN
VERSION:2.0
X-WR-TIMEZONE:Europe/Rome
BEGIN:VTIMEZONE
TZID:Europe/Rome
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
TZNAME:CEST
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
TZNAME:CET
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE
BEGIN:VEVENT
DTSTART;TZID=Europe/Rome:20300115T100000
DTEND;TZID=Europe/Rome:20300115T110000
UID:inverno@google.com
SUMMARY:App Rossi\\, prima visita
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Europe/Rome:20300716T100000
DTEND;TZID=Europe/Rome:20300716T110000
UID:estate@google.com
SUMMARY:app Verdi
END:VEVENT
BEGIN:VEVENT
DTSTART:20300716T080000Z
UID:utc@google.com
SUMMARY:App in UTC senza fine
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20300115
DTEND;VALUE=DATE:20300116
UID:giorno@google.com
SUMMARY:App tutto il giorno
END:VEVENT
BEGIN:VEVENT
DTSTART:20300716T080000Z
UID:altro@google.com
SUMMARY:Dentista
END:VEVENT
END:VCALENDAR
""".replace('\n', '\r\n').encode()


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


class InvitationTimesTest(TestCase):

    def invitations(self, day):
        """Lo stesso orario, dalle 10:00 alle 11:00, nei due tipi di invito."""
        appointment = AppointmentFactory(date=day, time=time(10, 0), slot_count=2)
        submission = DomiciliazioniSubmissionFactory(data_udienza=day, ora_udienza=time(10, 0))
        return {
            'prenotazione': generate_ical(appointment),
            'domiciliazione': generate_domiciliazione_ical(submission),
        }

    def value(self, ical, name):
        ical = ical.decode() if isinstance(ical, bytes) else ical
        return re.search(rf'^{name}:(.*?)\r?$', ical, re.M).group(1)

    def test_event_keeps_the_chosen_time_all_year(self):
        for day in (WINTER, SUMMER):
            for kind, ical in self.invitations(day).items():
                with self.subTest(kind=kind, day=day):
                    self.assertEqual(self.value(ical, 'DTSTART'), f'{day:%Y%m%d}T100000')
                    self.assertEqual(self.value(ical, 'DTEND'), f'{day:%Y%m%d}T110000')

    def test_creation_time_is_utc_all_year(self):
        for day, now in ((WINTER, utc(2098, 1, 5, 23, 30, 5)), (SUMMER, utc(2098, 7, 5, 22, 30, 5))):
            with patch('django.utils.timezone.now', return_value=now):
                for kind, ical in self.invitations(day).items():
                    with self.subTest(kind=kind, now=now):
                        self.assertEqual(self.value(ical, 'DTSTAMP'), f'{now:%Y%m%dT%H%M%SZ}')

    def test_no_function_due_for_removal(self):
        with warnings.catch_warnings():
            warnings.filterwarnings('error', message='.*utcnow', category=DeprecationWarning)
            self.invitations(SUMMER)


@override_settings(GOOGLE_CALENDAR_ICAL_URL='https://calendar.example.com/basic.ics')
class GoogleFeedTimesTest(TestCase):

    def test_events_are_read_at_the_right_time_all_year(self):
        with patch('requests.get', return_value=Mock(content=FEED)):
            events = fetch_calendar_events()

        self.assertEqual({event['uid'].split('@')[0]: (event['summary'], event['start'], event['end']) for event in events}, {
            'inverno': ('App Rossi, prima visita', utc(2030, 1, 15, 9), utc(2030, 1, 15, 10)),
            'estate': ('app Verdi', utc(2030, 7, 16, 8), utc(2030, 7, 16, 9)),
            'utc': ('App in UTC senza fine', utc(2030, 7, 16, 8), utc(2030, 7, 16, 8, 30)),
            'giorno': ('App tutto il giorno', utc(2030, 1, 14, 23), utc(2030, 1, 15, 23)),
        })
