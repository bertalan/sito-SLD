"""
"Reinvia email" dalle liste delle prenotazioni, nell'admin Wagtail e in quello Django.
"""
import smtplib
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.mail import EmailMessage
from django.test import TestCase
from django.urls import reverse

from booking import email_service
from tests.factories import STUDIO_INBOX, AppointmentFactory, SiteSettingsFactory


class TestResendEmailBulkActionRegistration(TestCase):
    """Test che l'azione bulk sia registrata correttamente."""
    
    def test_resend_email_action_class_exists(self):
        """L'azione ResendEmailBulkAction deve esistere."""
        from booking.wagtail_bulk_actions import ResendEmailBulkAction
        self.assertIsNotNone(ResendEmailBulkAction)
    
    def test_action_is_snippet_bulk_action(self):
        """L'azione deve estendere SnippetBulkAction."""
        from booking.wagtail_bulk_actions import ResendEmailBulkAction
        from wagtail.snippets.bulk_actions.snippet_bulk_action import SnippetBulkAction
        self.assertTrue(issubclass(ResendEmailBulkAction, SnippetBulkAction))
    
    def test_action_applies_to_appointment_model(self):
        """L'azione deve applicarsi solo al modello Appointment."""
        from booking.wagtail_bulk_actions import ResendEmailBulkAction
        from booking.models import Appointment
        self.assertIn(Appointment, ResendEmailBulkAction.models)
    
    def test_action_has_correct_display_name(self):
        """L'azione deve avere il nome corretto per l'UI."""
        from booking.wagtail_bulk_actions import ResendEmailBulkAction
        self.assertIn("email", ResendEmailBulkAction.display_name.lower())
    
    def test_action_has_correct_action_type(self):
        """L'azione deve avere un action_type unico."""
        from booking.wagtail_bulk_actions import ResendEmailBulkAction
        self.assertEqual(ResendEmailBulkAction.action_type, "resend_email")


class ResendTestMixin:
    """
    Dalla lista delle prenotazioni all'invio vero (posta in memoria): lo studio legge
    a chi è arrivata ogni email. Uguale nei due admin.
    """

    def setUp(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        SiteSettingsFactory()

    def resend(self, *appointments):
        """I messaggi mostrati allo studio, come (tipo, testo)."""
        response = self.post(appointments)
        self.assertEqual(response.redirect_chain[-1][1], 302)
        return [(m.level_tag, str(m)) for m in response.context['messages']]

    def failing_for(self, *addresses):
        """La posta rifiuta questi destinatari e consegna agli altri."""
        send = EmailMessage.send

        def refuse(email, *args, **kwargs):
            if set(email.to) & set(addresses):
                raise smtplib.SMTPRecipientsRefused({a: (550, b'no') for a in email.to})
            return send(email, *args, **kwargs)

        return patch('django.core.mail.EmailMessage.send', refuse)

    def test_both_emails_are_sent(self):
        first, second = AppointmentFactory.create_batch(2, confirmed=True)

        [(level, text)] = self.resend(first, second)

        self.assertEqual(level, 'success')
        self.assertIn('2 appuntamento/i', text)
        self.assertCountEqual([email.to for email in mail.outbox], [
            [first.email], [second.email], [STUDIO_INBOX], [STUDIO_INBOX]])

    def test_only_one_of_the_two_emails(self):
        sent = AppointmentFactory(confirmed=True)
        partial = AppointmentFactory(confirmed=True, last_name='Neri')
        for refused, text in (
            (partial.email, "il cliente non l'ha ricevuta"),
            (STUDIO_INBOX, "lo studio non l'ha ricevuta"),
        ):
            with self.subTest(refused), self.failing_for(refused):
                shown = dict(self.resend(partial))
                self.assertEqual(list(shown), ['warning'])
                self.assertIn(text, shown['warning'])
                self.assertIn('Anna Neri', shown['warning'])

        with self.failing_for(partial.email):
            shown = dict(self.resend(sent, partial))
        self.assertIn('1 appuntamento/i', shown['success'])
        self.assertNotIn('Verdi', shown['warning'])

    def test_no_email_is_sent(self):
        appointment = AppointmentFactory(confirmed=True, last_name='Neri')

        with self.failing_for(appointment.email, STUDIO_INBOX):
            [(level, text)] = self.resend(appointment)

        self.assertEqual(level, 'error')
        self.assertIn('Nessuna email inviata', text)
        self.assertIn('Anna Neri', text)
        self.assertNotIn('SMTP', text)

    def test_customer_name_is_escaped(self):
        """Wagtail stampa i messaggi con |safe."""
        appointment = AppointmentFactory(lead=True, first_name='<script>alert(1)</script>')

        content = self.post([appointment]).content.decode()

        self.assertIn('ancora da ricontattare: &lt;script&gt;alert(1)&lt;/script&gt; Verdi', content)

    def test_unexpected_error_does_not_stop_the_others(self):
        broken, good = AppointmentFactory(confirmed=True), AppointmentFactory(confirmed=True)
        generate = email_service.generate_ical
        with patch.object(email_service, 'generate_ical',
                          lambda a: 1 / 0 if a.pk == broken.pk else generate(a)):
            shown = dict(self.resend(broken, good))

        self.assertEqual(sorted(shown), ['error', 'success'])
        self.assertEqual(len(mail.outbox), 2)

    def test_lead_is_not_told_it_is_booked(self):
        [(level, text)] = self.resend(AppointmentFactory(lead=True))

        self.assertEqual(level, 'error')
        self.assertIn('ancora da ricontattare', text)
        self.assertEqual(mail.outbox, [])


class WagtailResendTest(ResendTestMixin, TestCase):

    def url(self, appointments):
        url = reverse('wagtail_bulk_action', args=['booking', 'appointment', 'resend_email'])
        ids = '&'.join(f'id={a.pk}' for a in appointments)
        back = reverse('wagtailsnippets_booking_appointment:list')
        return f'{url}?next={back}&{ids}'

    def post(self, appointments):
        return self.client.post(self.url(appointments), follow=True)

    def login_with(self, *permissions):
        """Un utente del pannello che non è amministratore."""
        user = User.objects.create_user('redattore')
        user.user_permissions.set(Permission.objects.filter(codename__in=['access_admin', *permissions]))
        self.client.force_login(user)

    def test_who_can_edit_bookings_can_send(self):
        self.login_with('change_appointment')
        appointment = AppointmentFactory(confirmed=True)

        self.assertContains(self.client.get(self.url([appointment])), appointment.email)
        self.post([appointment])

        self.assertEqual(len(mail.outbox), 2)

    def test_others_neither_send_nor_see_the_customers(self):
        appointment = AppointmentFactory(confirmed=True)
        for permissions in ((), ('view_appointment',)):
            with self.subTest(permissions):
                User.objects.filter(username='redattore').delete()
                self.login_with(*permissions)

                response = self.client.get(self.url([appointment]))
                self.assertContains(response, 'Non hai i permessi')
                self.assertNotContains(response, appointment.email)
                self.assertNotContains(response, appointment.last_name)

                self.post([appointment])
                self.assertEqual(mail.outbox, [])


class DjangoAdminResendTest(ResendTestMixin, TestCase):

    def post(self, appointments):
        return self.client.post(reverse('admin:booking_appointment_changelist'), {
            'action': 'resend_confirmation_email', '_selected_action': [a.pk for a in appointments],
        }, follow=True)

    def test_who_can_only_look_does_not_send(self):
        user = User.objects.create_user('redattore', is_staff=True)
        user.user_permissions.set(Permission.objects.filter(codename='view_appointment'))
        self.client.force_login(user)

        self.post([AppointmentFactory(confirmed=True)])

        self.assertEqual(mail.outbox, [])
