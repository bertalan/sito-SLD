"""La pagina contatti non mostra un form: non deve accettarne l'invio."""
from django.core import mail
from django.test import TestCase, override_settings
from wagtail.contrib.forms.models import FormSubmission

from contact.models import ContactFormField, ContactPage
from sld_project.tests import setup_wagtail_home


class ContactPagePostTest(TestCase):

    def setUp(self):
        self.page = ContactPage(
            title='Contatti', slug='contatti',
            to_address='studio@example.com', from_address='sito@example.com',
        )
        setup_wagtail_home().add_child(instance=self.page)

    def assert_post_refused(self, data):
        response = self.client.post('/contatti/', data)

        self.assertEqual(response.status_code, 405)
        self.assertEqual(mail.outbox, [])
        self.assertFalse(FormSubmission.objects.exists())

    def test_empty_post_is_refused(self):
        """Senza campi definiti ogni invio era valido: partiva un'email vuota."""
        self.assert_post_refused({})

    def test_post_is_refused_even_with_form_fields(self):
        """I campi definiti nell'admin non bastano: la pagina non li mostra."""
        ContactFormField.objects.create(
            page=self.page, label='Messaggio', field_type='multiline', required=True)

        self.assert_post_refused({'messaggio': 'Compra ora'})

    def test_page_is_still_readable_and_shows_no_form(self):
        """Se un domani il template mostra un form, il POST va riaperto."""
        response = self.client.get('/contatti/')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, '<form')
        self.assertEqual(self.client.head('/contatti/').status_code, 200)

    @override_settings(BOOKING_SLOT_DURATION=45)
    def test_consultation_length_is_the_configured_one(self):
        self.assertContains(self.client.get('/contatti/'), 'Consulenza legale di 45 minuti')
