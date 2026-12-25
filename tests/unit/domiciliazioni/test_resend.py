"""
"Reinvia email" dall'admin Django delle domiciliazioni: lo studio legge a chi è arrivata.
"""
import smtplib
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.mail import EmailMessage
from django.test import TestCase
from django.urls import reverse

from domiciliazioni import views
from tests.factories import STUDIO_INBOX, DomiciliazioniSubmissionFactory, SiteSettingsFactory

LIST = reverse('admin:domiciliazioni_domiciliazionisubmission_changelist')


class ResendTest(TestCase):

    def setUp(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        SiteSettingsFactory()

    def post(self, submissions):
        return self.client.post(LIST, {
            'action': 'resend_domiciliazione_email', '_selected_action': [s.pk for s in submissions],
        }, follow=True)

    def resend(self, *submissions):
        """I messaggi mostrati allo studio, per tipo."""
        response = self.post(submissions)
        self.assertEqual(response.redirect_chain, [(LIST, 302)])
        return {m.level_tag: str(m) for m in response.context['messages']}

    def failing_for(self, *addresses):
        """La posta rifiuta questi destinatari e consegna agli altri."""
        send = EmailMessage.send

        def refuse(email, *args, **kwargs):
            if set(email.to) & set(addresses):
                raise smtplib.SMTPRecipientsRefused({a: (550, b'no') for a in email.to})
            return send(email, *args, **kwargs)

        return patch('django.core.mail.EmailMessage.send', refuse)

    def test_both_emails_are_sent(self):
        first, second = DomiciliazioniSubmissionFactory.create_batch(2)

        shown = self.resend(first, second)

        self.assertEqual(list(shown), ['success'])
        self.assertIn('2 domiciliazione/i', shown['success'])
        self.assertCountEqual([email.to for email in mail.outbox], [
            [first.email], [second.email], [STUDIO_INBOX], [STUDIO_INBOX]])
        first.refresh_from_db()
        self.assertIsNotNone(first.studio_notified_at)

    def test_only_one_of_the_two_emails(self):
        sent = DomiciliazioniSubmissionFactory(numero_rg='5/2098')
        partial = DomiciliazioniSubmissionFactory(numero_rg='77/2098')
        for refused, text in (
            (partial.email, "il collega non l'ha ricevuta"),
            (STUDIO_INBOX, "lo studio non l'ha ricevuta"),
        ):
            with self.subTest(refused), self.failing_for(refused):
                shown = self.resend(partial)
                self.assertEqual(list(shown), ['warning'])
                self.assertIn(text, shown['warning'])
                self.assertIn('Avv. Luca Bianchi, R.G. 77/2098', shown['warning'])

        with self.failing_for(partial.email):
            shown = self.resend(sent, partial)
        self.assertIn('1 domiciliazione/i', shown['success'])
        self.assertNotIn(sent.numero_rg, shown['warning'])

    def test_no_email_is_sent(self):
        submission = DomiciliazioniSubmissionFactory(numero_rg='')

        with self.failing_for(submission.email, STUDIO_INBOX):
            shown = self.resend(submission)

        self.assertEqual(list(shown), ['error'])
        self.assertIn('Nessuna email inviata', shown['error'])
        self.assertIn('Avv. Luca Bianchi, R.G. non indicato', shown['error'])
        self.assertNotIn('SMTP', shown['error'])

    def test_unexpected_error_does_not_stop_the_others(self):
        broken, good = DomiciliazioniSubmissionFactory.create_batch(2)
        generate = views.generate_domiciliazione_ical
        with patch.object(views, 'generate_domiciliazione_ical',
                          lambda s: 1 / 0 if s.pk == broken.pk else generate(s)), \
                self.assertLogs('domiciliazioni', 'ERROR') as logs:
            shown = self.resend(broken, good)

        self.assertEqual(sorted(shown), ['error', 'success'])
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn(f'n. {broken.pk}: ZeroDivisionError', logs.output[0])

    def test_who_can_only_view_cannot_send(self):
        user = User.objects.create_user('redattore', is_staff=True)
        user.user_permissions.add(Permission.objects.get(codename='view_domiciliazionisubmission'))
        self.client.force_login(user)
        submission = DomiciliazioniSubmissionFactory()

        self.post([submission])

        self.assertEqual(mail.outbox, [])
