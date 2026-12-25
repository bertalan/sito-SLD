"""
Pagamenti che il sito non può chiudere da solo: avviso allo studio e pagina
per il cliente.
"""
import re
import smtplib
from decimal import Decimal
from unittest.mock import patch

import requests
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from booking.models import Appointment
from home.templatetags.seo_tags import b64encode
from sld_project.models import SiteSettings
from tests.factories import STUDIO_INBOX, AppointmentFactory, SiteSettingsFactory
from tests.paypal import LivePaymentTestCase, paypal_error
from tests.stripe import active_stripe, post_webhook, stripe_session


class StudioAlertTest(LivePaymentTestCase):

    def setUp(self):
        super().setUp()
        self.appointment = AppointmentFactory(paypal_pending=True)
        self.order = self.paypal.add_order(self.appointment)

    def collect(self, value):
        self.order['purchase_units'][0]['amount']['value'] = value

    def lose_the_answer(self, *, collected=True):
        self.paypal.fail_capture(requests.ReadTimeout('timeout'), collected=collected)

    def assert_alert(self, alert, *texts):
        self.assertEqual(alert.to, [STUDIO_INBOX])
        self.assertIn(f'n. {self.appointment.pk}', alert.subject)
        for text in (f'n. {self.appointment.pk}', self.appointment.paypal_payment_id, *texts):
            self.assertIn(text, alert.body)

    def test_wrong_amount(self):
        self.collect('59.99')

        for _ in range(3):
            self.return_from_paypal(self.appointment)

        [alert] = self.alerts
        self.assert_alert(alert, 'Importo: 59,99 EUR', 'dovuti 60,00 EUR', self.appointment.phone)
        self.assertEqual(alert.reply_to, [self.appointment.email])

    def test_capture_under_review_by_paypal(self):
        self.paypal.capture_status = 'PENDING'

        self.return_from_paypal(self.appointment)

        [alert] = self.alerts
        self.assert_alert(alert, 'Importo: 60,00 EUR', 'PENDING')

    def test_lost_answer_is_reported_once_however_many_reloads(self):
        for _ in range(5):
            self.lose_the_answer(collected=False)
            self.return_from_paypal(self.appointment)

        [alert] = self.alerts
        self.assert_alert(alert, 'Importo: non noto', self.appointment.phone)

    def test_recovered_payment_adds_only_the_usual_emails(self):
        self.lose_the_answer()
        self.return_from_paypal(self.appointment)

        self.return_from_paypal(self.appointment)

        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(len(self.confirmations), 2)

    def test_uncertain_then_wrong_amount_are_two_different_alerts(self):
        self.collect('59.99')
        self.lose_the_answer()
        self.return_from_paypal(self.appointment)

        self.return_from_paypal(self.appointment)

        uncertain, review = self.alerts
        self.assert_alert(uncertain, 'Importo: non noto')
        self.assert_alert(review, 'Importo: 59,99 EUR')

    def test_cancelled_during_the_capture(self):
        self.paypal.during_capture = lambda: Appointment.objects.update(status='cancelled')

        self.return_from_paypal(self.appointment)

        [alert] = self.alerts
        self.assert_alert(alert, 'Importo: 60,00 EUR', 'annullata')

    def test_booking_deleted_during_the_capture(self):
        self.paypal.during_capture = lambda: Appointment.objects.all().delete()

        self.return_from_paypal(self.appointment)

        [alert] = self.alerts
        self.assert_alert(alert, 'Importo: 60,00 EUR', 'non è più nel sito')

    def test_double_click_in_progress_is_not_an_alarm(self):
        """L'altra richiesta è ancora al lavoro: se serve, avvisa lei."""
        self.paypal.fail_capture(paypal_error(409, 'RESOURCE_CONFLICT', 'PREVIOUS_REQUEST_IN_PROGRESS'))

        response = self.return_from_paypal(self.appointment)

        self.assertContains(response, 'IN VERIFICA')
        self.assertEqual(self.alerts, [])

    def test_ordinary_outcomes_raise_no_alarm(self):
        self.return_from_paypal(self.appointment)
        refused = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(refused, approved=False)
        self.return_from_paypal(refused)
        self.return_from_paypal(refused, token='ALTRO')

        self.assertEqual(self.alerts, [])

    @active_stripe
    def test_stripe_payment(self):
        appointment = AppointmentFactory(stripe_pending=True)

        for _ in range(2):
            post_webhook(self.client, stripe_session(appointment, amount_total=5999))

        [alert] = self.alerts
        self.assertIn(f'n. {appointment.pk}', alert.body)
        self.assertIn('Importo: 59,99 EUR', alert.body)

    @active_stripe
    def test_stripe_payment_for_something_else(self):
        """Lo stesso conto Stripe può incassare anche altro."""
        post_webhook(self.client, stripe_session(self.appointment, metadata={}))

        self.assertEqual(self.alerts, [])

    @active_stripe
    def test_stripe_payment_for_a_missing_booking(self):
        appointment = AppointmentFactory(stripe_pending=True)
        session = stripe_session(appointment)
        appointment.delete()

        for _ in range(2):
            post_webhook(self.client, session)

        self.assertEqual(len(self.alerts), 1)


class AlertFailureTest(LivePaymentTestCase):
    """L'avviso non decide l'esito per il cliente."""

    def setUp(self):
        super().setUp()
        self.appointment = AppointmentFactory(paypal_pending=True)
        self.order = self.paypal.add_order(self.appointment)

    def mail_server_refuses(self):
        # Le eccezioni SMTP riportano gli indirizzi rifiutati
        return patch('django.core.mail.EmailMultiAlternatives.send',
                     side_effect=smtplib.SMTPRecipientsRefused({self.appointment.email: (550, b'no')}))

    def test_customer_sees_the_same_page_and_logs_stay_clean(self):
        self.order['purchase_units'][0]['amount']['value'] = '59.99'

        with self.mail_server_refuses(), self.assertLogs('booking', 'INFO') as logs:
            response = self.return_from_paypal(self.appointment)

        self.assertContains(response, 'contatta lo studio')
        self.appointment.refresh_from_db()
        self.assertEqual(self.appointment.amount_paid, Decimal('59.99'))
        for personal in (self.appointment.email, self.appointment.last_name, self.appointment.phone):
            self.assertNotIn(personal, ' '.join(logs.output))

    def test_error_while_preparing_the_alert(self):
        self.order['purchase_units'][0]['amount']['value'] = '59.99'

        with patch('booking.email_service.format_date_italian', side_effect=ValueError):
            response = self.return_from_paypal(self.appointment)

        self.assertContains(response, 'PAGAMENTO<br/>RICEVUTO')

    def test_alert_waits_for_the_missing_alert_email(self):
        SiteSettingsFactory(alert_email='')
        self.paypal.fail_capture(requests.ReadTimeout('timeout'))
        with self.assertLogs('sld_project', 'ERROR') as logs:
            response = self.return_from_paypal(self.appointment)

        self.assertContains(response, 'contatta lo studio')
        self.assertEqual(mail.outbox, [])
        self.assertIn('Impostazioni Studio', logs.output[0])

        # Compilato il campo, l'avviso parte appena il cliente ricarica la pagina
        SiteSettingsFactory()
        self.paypal.fail_capture(requests.ReadTimeout('timeout'))
        self.return_from_paypal(self.appointment)
        self.assertEqual(len(self.alerts), 1)

    def test_failed_alert_is_sent_at_the_next_reload(self):
        self.paypal.fail_capture(requests.ReadTimeout('timeout'))
        with self.mail_server_refuses():
            self.return_from_paypal(self.appointment)
        self.assertEqual(self.alerts, [])

        self.paypal.fail_capture(requests.ReadTimeout('timeout'))
        self.return_from_paypal(self.appointment)

        self.assertEqual(len(self.alerts), 1)


class MissedReviewAlertTest(LivePaymentTestCase):
    """
    Incasso da verificare di cui lo studio non sa nulla: la posta non andava. Come per i
    lead, l'avviso riparte con la prossima email allo studio, senza aspettare il cliente.
    """

    def setUp(self):
        super().setUp()
        self.appointment = self.collect_wrong_amount(paypal_pending=True)

    def refused_mail(self):
        return patch('django.core.mail.EmailMultiAlternatives.send', side_effect=ConnectionRefusedError)

    def collect_wrong_amount(self, **fields):
        """Incasso di 59,99 EUR invece di 60 mentre la posta non funziona."""
        appointment = AppointmentFactory(**fields)
        self.paypal.add_order(appointment)['purchase_units'][0]['amount']['value'] = '59.99'
        with self.refused_mail(), self.assertLogs('booking', 'ERROR'):
            self.assertContains(self.return_from_paypal(appointment), 'PAGAMENTO<br/>RICEVUTO')
        self.assertEqual(mail.outbox, [])
        return appointment

    def someone_pays(self):
        appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(appointment)
        self.assertIn('/prenota/success/', self.return_from_paypal(appointment)['Location'])

    def assert_told(self):
        [alert] = self.alerts
        for text in (f'n. {self.appointment.pk}', self.appointment.paypal_payment_id, 'Importo: 59,99 EUR',
                     'dovuti 60,00 EUR', self.appointment.phone):
            self.assertIn(text, alert.body)

    def test_leaves_with_the_next_booking(self):
        self.someone_pays()

        self.assert_told()
        self.assertEqual(len(self.confirmations), 2)

    def test_leaves_with_the_next_lead(self):
        with override_settings(PAYPAL_MODE='off'):
            self.checkout('paypal')

        self.assert_told()
        self.assertEqual(len(self.confirmations), 1)

    def test_leaves_when_the_customer_reloads(self):
        self.return_from_paypal(self.appointment)

        self.assert_told()

    def test_first_alert_of_a_former_lead_does_not_count(self):
        """Il lead era stato segnalato, poi ha avuto il link e ha pagato."""
        self.appointment.delete()
        self.appointment = self.collect_wrong_amount(paypal_pending=True, studio_notified_at=timezone.now())

        self.someone_pays()

        self.assert_told()

    def test_leaves_only_once(self):
        for _ in range(3):
            self.someone_pays()
            self.return_from_paypal(self.appointment)
            cache.clear()  # un altro processo del server

        self.assert_told()

    def test_nothing_to_say_once_the_studio_has_decided(self):
        for status in ('confirmed', 'cancelled'):
            Appointment.objects.filter(pk=self.appointment.pk).update(status=status)
            self.someone_pays()

        self.assertEqual(self.alerts, [])

    def test_no_insisting_while_mail_is_down(self):
        with self.refused_mail() as send:
            self.someone_pays()

        self.assertEqual(send.call_count, 2)  # le conferme a cliente e studio

    def test_lead_who_paid_is_not_described_as_unpaid(self):
        Appointment.objects.filter(pk=self.appointment.pk).update(status='lead')

        with override_settings(PAYPAL_MODE='off'):
            self.checkout('paypal', email='altro@example.com')

        self.assert_told()
        [lead] = self.confirmations
        self.assertEqual(lead.reply_to, ['altro@example.com'])


class ContactsTest(LivePaymentTestCase):
    """La pagina porta i recapiti dello studio, se compilati."""

    def setUp(self):
        super().setUp()
        self.appointment = AppointmentFactory(paypal_pending=True)
        self.paypal.add_order(self.appointment)
        self.paypal.fail_capture(requests.ReadTimeout('timeout'))

    def set_contacts(self, **contacts):
        site_settings = SiteSettings.get_current()
        for name, value in contacts.items():
            setattr(site_settings, name, value)
        site_settings.save()

    def test_contacts_are_shown(self):
        self.set_contacts(phone='+39 0832 000111', email='studio@example.com')

        [box] = self.contact_box(self.return_from_paypal(self.appointment))

        self.assertIn('+39 0832 000111', box)
        self.assertIn(b64encode('studio@example.com'), box)

    def test_missing_contacts_leave_no_trace(self):
        self.set_contacts(phone='', email='')

        self.assertEqual(self.contact_box(self.return_from_paypal(self.appointment)), [])

    def contact_box(self, response):
        return re.findall(r'<div id="recapiti-studio".*?</div>', response.content.decode(), re.DOTALL)
