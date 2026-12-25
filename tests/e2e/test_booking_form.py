"""
Test E2E del modulo di prenotazione: cosa parte davvero dal browser.

La richiesta al checkout viene intercettata: sul server non resta nessuna prenotazione.
"""
import json
import re

import pytest
from playwright.sync_api import Page, expect

from conftest import BASE_URL

INVOICE = {
    'invoice_name': 'Verdi Srl', 'invoice_address': 'Via Garibaldi, 12', 'invoice_zip': '73100',
    'invoice_city': 'Lecce', 'invoice_province': 'LE', 'invoice_country': 'Italia',
    'invoice_vat': 'IT01234567890', 'invoice_sdi': 'ABC1234', 'invoice_pec': 'fatture@pec.example.com',
}


@pytest.fixture
def form(page: Page):
    """Modulo compilato, con data e ora già scelte; page.sent sono i dati inviati."""
    page.sent = []

    def answer(route):
        page.sent.append(dict(re.findall(r'name="(\w+)"\r\n\r\n(.*?)\r\n--', route.request.post_data, re.S)))
        route.fulfill(status=400, content_type='application/json', body=json.dumps({'error': 'PEC: esempio'}))

    page.route('**/prenota/checkout/', answer)
    page.goto(f'{BASE_URL}/prenota/')
    page.evaluate("selectedDate = '2099-01-05'; selectedTime = '10:00'; setSubmitReady(true)")
    for name, value in {'first_name': 'Anna', 'last_name': 'Verdi', 'email': 'anna@example.com',
                        'phone': '+39 333 1234567', 'notes': 'Prova'}.items():
        page.fill(f'[name={name}]', value)
    page.check('[name=privacy_consent]')
    return page


def submit(page):
    page.click('#submit-btn')
    alert = page.locator('#form-error')
    expect(alert).not_to_be_empty()
    return alert.inner_text()


def test_invoice_data_are_sent_and_kept_after_an_error(form):
    form.evaluate('toggleInvoiceSection()')
    for name, value in INVOICE.items():
        form.fill(f'[name={name}]', value)

    assert submit(form) == 'PEC: esempio'

    [sent] = form.sent
    assert {name: sent[name] for name in INVOICE} == INVOICE
    for name, value in INVOICE.items():
        expect(form.locator(f'[name={name}]')).to_have_value(value)


def test_request_leaves_whatever_the_payment_methods(form):
    """Con PayPal e Stripe spenti il metodo è un campo nascosto, non una scelta."""
    submit(form)

    assert form.sent[0]['payment_method'] in ('paypal', 'stripe', 'deferred')


def test_wrong_pec_in_the_closed_section_is_shown(form):
    form.evaluate('toggleInvoiceSection()')
    form.fill('[name=invoice_pec]', 'fatture')
    form.evaluate('toggleInvoiceSection()')

    form.click('#submit-btn')

    expect(form.locator('[name=invoice_pec]')).to_be_focused()
    assert form.sent == []
