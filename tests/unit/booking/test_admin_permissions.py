"""
Le pagine del pannello con i dati dei clienti chiedono i permessi sugli appuntamenti,
non solo l'accesso al pannello.
"""
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from tests.factories import AppointmentFactory

LOOK = ['booking_calendar', 'booking_alignment_check', 'booking_download_ics']
PAYMENTS = ['booking_refund', 'booking_send_payment_link']


@patch('booking.google_calendar.sync_google_calendar_events', return_value=True)
class AdminPermissionsTest(TestCase):

    def opened(self, *permissions):
        """Le pagine che si aprono con questi permessi."""
        user = User.objects.create_user('redattore')
        user.user_permissions.set(Permission.objects.filter(codename__in=['access_admin', *permissions]))
        self.client.force_login(user)
        appointment = AppointmentFactory(confirmed=True)
        names = []
        for name in LOOK + PAYMENTS:
            args = [] if name in LOOK[:2] else [appointment.pk]
            response = self.client.get(reverse(name, args=args))
            if response.get('Location') != reverse('wagtailadmin_home'):
                names.append(name)
        return names

    def test_access_to_the_panel_is_not_enough(self, _sync):
        self.assertEqual(self.opened(), [])

    def test_who_can_look_does_not_handle_payments(self, _sync):
        self.assertEqual(self.opened('view_appointment'), LOOK)

    def test_who_can_edit_opens_everything(self, _sync):
        self.assertEqual(self.opened('change_appointment'), LOOK + PAYMENTS)
