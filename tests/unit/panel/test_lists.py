"""
Le liste del pannello: colonne, ricerca, filtri e ordinamento.
"""
from datetime import date, time

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from tests.factories import (
    FREE_MONDAY,
    AppointmentAttachmentFactory,
    AppointmentFactory,
    AvailabilityRuleFactory,
    DomiciliazioniDocumentFactory,
    DomiciliazioniSubmissionFactory,
)
from tests.panel import PanelMixin


class ListTestCase(PanelMixin, TestCase):
    viewset = None

    def list(self, **params):
        return self.open(reverse(f'{self.viewset}:list'), params)

    def assert_rows(self, page, *objects):
        self.assertEqual(page.rows(f'{self.viewset}:edit'), [obj.pk for obj in objects])

    def assert_sorted_by(self, column, *objects):
        """Un clic sul titolo della colonna."""
        page = self.list()
        self.assert_rows(self.open(page.link(column)), *objects)


class AppointmentListTest(ListTestCase):
    viewset = 'wagtailsnippets_booking_appointment'

    def setUp(self):
        super().setUp()
        self.lead = AppointmentFactory(
            lead=True, first_name='Carla', last_name='Neri', email='carla@example.com',
            date=FREE_MONDAY, time=time(9, 0))
        self.paid = AppointmentFactory(
            confirmed=True, video=True, first_name='Bruno', last_name='Zanetti', email='bruno@example.com',
            date=FREE_MONDAY, time=time(11, 30))
        self.cancelled = AppointmentFactory(
            cancelled_paid=True, first_name='Dario', last_name='Amato', email='dario@example.com',
            date=date(2098, 1, 7), time=time(10, 0))

    def test_latest_first(self):
        self.assert_rows(self.list(), self.cancelled, self.paid, self.lead)

    def test_columns(self):
        AppointmentAttachmentFactory.create_batch(2, appointment=self.lead)

        text = self.list(q='Neri').text

        for shown in ('Nome', 'Cognome', 'Data', 'Ora', '📎 Allegati', 'Stato', 'Carla', 'Neri', '09:00', '✓ 2',
                      'Da ricontattare'):
            self.assertIn(shown, text)

    def test_search(self):
        for query, expected in (
            ('carla', [self.lead]), ('Zanetti', [self.paid]), ('dario@example.com', [self.cancelled]),
            ('nessuno', []),
        ):
            with self.subTest(query):
                self.assert_rows(self.list(q=query), *expected)

    def test_filters(self):
        for params, expected in (
            ({'status': 'lead'}, [self.lead]),
            ({'status': 'pending'}, []),
            ({'date': '06/01/2098'}, [self.paid, self.lead]),
            ({'consultation_type': 'video'}, [self.paid]),
            ({'status': 'confirmed', 'q': 'carla'}, []),
        ):
            with self.subTest(params):
                self.assert_rows(self.list(**params), *expected)

    def test_sorting(self):
        self.assert_sorted_by('Cognome', self.cancelled, self.lead, self.paid)
        # La colonna Stato mostra l'etichetta e ordina sul valore salvato
        self.assert_sorted_by('Stato', self.cancelled, self.paid, self.lead)

    def test_reader_cannot_add_or_edit(self):
        reader = User.objects.create_user('segreteria')
        reader.user_permissions.set(Permission.objects.filter(codename__in=['access_admin', 'view_appointment']))
        self.client.force_login(reader)

        page = self.list()

        self.assertIn('Neri', page.text)
        self.assertIsNone(page.link('Aggiungi'))
        self.assert_rows(page)


class DomiciliazioniListTest(ListTestCase):
    viewset = 'wagtailsnippets_domiciliazioni_domiciliazionisubmission'

    def setUp(self):
        super().setUp()
        self.first = DomiciliazioniSubmissionFactory(
            nome_avvocato='Avv. Zeno Alfa', email='zeno@example.com', numero_rg='100/2098',
            parti_causa='Rossi contro Neri', data_udienza=FREE_MONDAY)
        self.second = DomiciliazioniSubmissionFactory(
            nome_avvocato='Avv. Berta Omega', email='berta@example.com', numero_rg='200/2098',
            parti_causa='Gialli contro Blu', data_udienza=date(2098, 2, 3),
            tribunale='tar', tipo_udienza='lavoro', status='accepted')

    def test_latest_request_first(self):
        self.assert_rows(self.list(), self.second, self.first)

    def test_columns(self):
        DomiciliazioniDocumentFactory(submission=self.first)

        text = self.list(q='100/2098').text

        for shown in ('Numero R.G.', 'Tribunale', 'Data udienza', '📎 Allegati', 'Stato', '100/2098',
                      'Avv. Zeno Alfa', '09:30', '✓ 1', 'In attesa'):
            self.assertIn(shown, text)

    def test_search(self):
        for query in ('Berta', 'berta@example.com', '200/2098', 'Gialli'):
            with self.subTest(query):
                self.assert_rows(self.list(q=query), self.second)

    def test_filters(self):
        for params in ({'status': 'accepted'}, {'tribunale': 'tar'}, {'tipo_udienza': 'lavoro'},
                       {'data_udienza': '03/02/2098'}):
            with self.subTest(params):
                self.assert_rows(self.list(**params), self.second)

    def test_sorting(self):
        self.assert_sorted_by('Nome e Cognome Avvocato', self.second, self.first)
        self.assert_sorted_by('Data udienza', self.first, self.second)


class AvailabilityRuleListTest(ListTestCase):
    viewset = 'wagtailsnippets_booking_availabilityrule'

    def setUp(self):
        super().setUp()
        self.friday = AvailabilityRuleFactory(name='Venerdì corto', weekday=4, is_active=False)
        self.monday = AvailabilityRuleFactory(name='Inizio settimana', weekday=0)

    def test_columns(self):
        for rule, shown in ((self.monday, ('Lunedì', '09:00 - 13:00', '✓ Attiva')),
                            (self.friday, ('Venerdì', '09:00 - 13:00', '✗ Disabilitata'))):
            with self.subTest(rule.name):
                page = self.list(weekday=rule.weekday)
                self.assert_rows(page, rule)
                for text in shown:
                    self.assertIn(text, page.text)

    def test_order_and_filter(self):
        self.assert_rows(self.list(), self.monday, self.friday)
        self.assert_rows(self.list(is_active='true'), self.monday)
