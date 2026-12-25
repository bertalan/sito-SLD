"""
Dati di fatturazione inviati dal modulo di prenotazione: sono facoltativi, ma ciò
che il cliente scrive arriva allo studio oppure gli si dice cosa correggere.
"""
from booking.models import Appointment
from tests.unit.booking.test_leads import LeadTestCase, payments_off

# Come li invia il modulo: tutti i campi, anche vuoti, con la nazione già compilata
EMPTY = {
    'invoice_name': '', 'invoice_address': '', 'invoice_zip': '', 'invoice_city': '', 'invoice_province': '',
    'invoice_country': 'Italia', 'invoice_vat': '', 'invoice_sdi': '', 'invoice_pec': '',
}
FULL = {
    'invoice_name': 'Verdi Srl', 'invoice_address': 'Via Garibaldi, 12', 'invoice_zip': '73100',
    'invoice_city': 'Lecce', 'invoice_province': 'le', 'invoice_country': 'Italia',
    'invoice_vat': 'it01234567890', 'invoice_sdi': 'abc1234', 'invoice_pec': 'Fatture@PEC.example.com',
}
SAVED = {
    **FULL, 'invoice_province': 'LE', 'invoice_vat': 'IT01234567890', 'invoice_sdi': 'ABC1234',
    'invoice_pec': 'fatture@pec.example.com',
}


class InvoiceDataTest(LeadTestCase):

    def assert_saved(self, expected):
        appointment = Appointment.objects.get()
        self.assertEqual({name: getattr(appointment, name) for name in expected}, expected)
        return appointment

    def test_paid_booking_reaches_the_studio_with_the_invoice_data(self):
        self.book(payment_method='paypal', **FULL)
        appointment = self.assert_saved(SAVED)
        self.paypal.approve(appointment.paypal_payment_id)

        self.return_from_paypal(appointment)

        [body] = [email.body for email in self.confirmations if email.subject.startswith('Nuova prenotazione')]
        for value in SAVED.values():
            self.assertIn(value, body)

    @payments_off
    def test_lead_keeps_the_invoice_data(self):
        self.assert_received(self.book(**FULL))

        self.assertEqual(self.assert_saved(SAVED).status, 'lead')

    @payments_off
    def test_vat_number_alone(self):
        self.assert_received(self.book(**{**EMPTY, 'invoice_vat': ' 01234567890 '}))

        self.assert_saved({'invoice_vat': '01234567890', 'invoice_name': None})

    @payments_off
    def test_untouched_section_is_not_invoice_data(self):
        """La nazione è già scritta nel modulo: da sola non vuol dire nulla."""
        self.assert_received(self.book(**EMPTY))

        appointment = self.assert_saved({**dict.fromkeys(EMPTY), 'invoice_country': 'Italia'})
        self.assertFalse(appointment.has_invoice_data)

    def test_mistakes_name_the_field(self):
        for name, value, text in (
            ('invoice_pec', 'fatture@pec', 'PEC: Inserisci un indirizzo email valido.'),
            ('invoice_province', 'L', 'Provincia: Scrivi la sigla di due lettere'),
            ('invoice_province', 'Lecce', 'Provincia: Scrivi la sigla di due lettere'),
            ('invoice_province', '73', 'Provincia: Scrivi la sigla di due lettere'),
            ('invoice_sdi', 'ABC', 'Codice SDI: Servono 7 lettere o numeri'),
            ('invoice_sdi', 'ABC12345', 'Codice SDI: Servono 7 lettere o numeri'),
            ('invoice_sdi', 'ABC-123', 'Codice SDI: Servono 7 lettere o numeri'),
            ('invoice_name', 'x' * 201, 'Intestatario: '),
            ('invoice_address', 'x' * 301, 'Indirizzo: '),
            ('invoice_zip', 'x' * 11, 'CAP: '),
            ('invoice_city', 'x' * 101, 'Città: '),
            ('invoice_country', 'x' * 101, 'Nazione: '),
            ('invoice_vat', 'x' * 21, 'P.IVA / Codice Fiscale: '),
        ):
            with self.subTest(name=name, value=value):
                self.assert_refused(self.book(payment_method='paypal', **{**FULL, name: value}), text)

    @payments_off
    def test_public_offices_have_a_six_character_code(self):
        self.assert_received(self.book(**{**FULL, 'invoice_sdi': 'UF1234'}))

        self.assert_saved({'invoice_sdi': 'UF1234'})
