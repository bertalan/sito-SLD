import json
from django.test import RequestFactory, TestCase, override_settings
from django.template import Context, Template
from wagtail.images.models import Image
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Site

from sld_project.models import SiteSettings

class SchemaOrgJsonLDTest(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

        # Il tag legge i dati dello studio da SiteSettings, non sono nel codice
        studio = SiteSettings.for_site(Site.objects.get(is_default_site=True))
        studio.address = "Piazza Mazzini 72"
        studio.city = "Lecce"
        studio.province = "Puglia"
        studio.cap = "73100"
        studio.maps_lat = "40.35333"
        studio.maps_lng = "18.17833"
        studio.save()

    def test_schema_org_jsonld_valid(self):
        # Simula una pagina Wagtail con attributi SEO
        class DummyPage:
            seo_title = "Studio Legale"
            title = "Home"
            search_description = "Descrizione SEO"
            url_path = "/home/"
            get_ancestors = lambda self, inclusive: []
        
        request = self.factory.get("/")
        page = DummyPage()
        context = Context({"request": request, "page": page})

        # Renderizza il tag custom
        template = Template("{% load seo_tags %}{% schema_org_jsonld %}")
        rendered = template.render(context)

        # Estrai il JSON dal tag script
        start = rendered.find('<script type="application/ld+json">') + len('<script type="application/ld+json">')
        end = rendered.find('</script>')
        jsonld = rendered[start:end].strip()
        data = json.loads(jsonld)

        # Test base: deve avere @context e @graph
        assert "@context" in data
        assert "@graph" in data
        assert isinstance(data["@graph"], list)

        # Test: deve contenere LegalService e WebPage
        types = [item["@type"] for item in data["@graph"] if "@type" in item]
        assert "LegalService" in types
        assert "WebPage" in types

        # Test: indirizzo Lecce corretto
        legal_service = next(item for item in data["@graph"] if item["@type"] == "LegalService")
        lecce = next(loc for loc in legal_service["location"] if "Lecce" in loc["name"])
        assert lecce["address"]["streetAddress"] == "Piazza Mazzini 72"

        # Test: orari di apertura sono una lista o vuoti
        for loc in legal_service["location"]:
            assert "openingHoursSpecification" in loc
            assert isinstance(loc["openingHoursSpecification"], list)

        # Puoi aggiungere altri assert per validare i campi richiesti da schema.org


# Valori riconoscibili: se compaiono nell'output, arrivano da settings.py
@override_settings(
    STUDIO_NAME='FINTO', STUDIO_PHONE='FINTO',
    STUDIO_ADDRESS='FINTO', STUDIO_CITY='FINTO', LAWYER_NAME='FINTO',
)
class SchemaOrgStudioDataTest(TestCase):
    """Nei dati strutturati va solo ciò che è scritto in Impostazioni Studio."""

    def setUp(self):
        # Come al primo accesso al sito: riga creata con i soli default del modello
        self.studio = SiteSettings.for_site(Site.objects.get(is_default_site=True))

    def fill(self, **fields):
        for name, value in fields.items():
            setattr(self.studio, name, value)
        self.studio.save()

    def render(self):
        context = Context({'request': RequestFactory().get('/')})
        return Template('{% load seo_tags %}{% schema_org_jsonld %}').render(context)

    def legal_service(self):
        """La voce LegalService, dal JSON letto come farebbe un motore di ricerca."""
        content = self.render().removeprefix('<script type="application/ld+json">')
        graph = json.loads(content.removesuffix('</script>'))['@graph']
        return next(item for item in graph if item['@type'] == 'LegalService')

    def test_empty_settings_publish_no_placeholder(self):
        """Senza dati i campi mancano: niente nomi, recapiti o luoghi inventati."""
        rendered = self.render()
        for placeholder in ('FINTO', 'finto@', 'Mario Rossi', 'example.', '12345678',
                            'Via Roma', 'Roma', 'Lazio', '00100', '41.9', '12.4'):
            self.assertNotIn(placeholder, rendered)

        service = self.legal_service()
        for field in ('email', 'telephone', 'address', 'areaServed', 'employee', 'sameAs'):
            self.assertNotIn(field, service)
        for field in ('address', 'geo', 'telephone'):
            self.assertNotIn(field, service['location'][0])

    def test_email_is_not_published(self):
        """Nelle pagine l'email è nascosta ai programmi che le raccolgono: qui sarebbe in chiaro."""
        self.fill(email='info@bianchi.example.com', lawyer_name='Avv. Anna Bianchi', phone='0832 000000')

        self.assertNotIn('@bianchi', self.render())
        self.assertEqual(self.legal_service()['employee']['telephone'], '0832 000000')

    def test_missing_coordinates_keep_the_real_data(self):
        """Senza coordinate si omettono solo quelle: gli altri dati restano veri."""
        self.fill(studio_name="Studio Legale Bianchi", lawyer_name='Avv. Anna Bianchi',
                  email='info@bianchi.example.com', phone='+39 0832 111111',
                  address='Piazza Mazzini 72', city='Lecce')

        service = self.legal_service()

        self.assertEqual(service['name'], 'Studio Legale Bianchi')
        self.assertEqual(service['employee']['name'], 'Anna Bianchi')
        self.assertEqual(service['telephone'], '+39 0832 111111')
        self.assertEqual(service['address'], {
            '@type': 'PostalAddress',
            'streetAddress': 'Piazza Mazzini 72',
            'addressLocality': 'Lecce',
            'addressCountry': 'IT',
        })
        self.assertEqual(service['areaServed'], [{'@type': 'City', 'name': 'Lecce'}])
        self.assertNotIn('geo', service['location'][0])

    def test_coordinates_are_published_only_if_valid(self):
        """Una coordinata illeggibile o impossibile vale come mancante."""
        self.fill(maps_lat='40.35333', maps_lng='18.17833')
        self.assertEqual(self.legal_service()['location'][0]['geo'], {
            '@type': 'GeoCoordinates', 'latitude': 40.35333, 'longitude': 18.17833,
        })

        for lat, lng in (('40.35333', ''), ('40° 21', '18.17833'), ('nan', '18.17833'),
                         ('40.35333', '1817833')):
            with self.subTest(lat=lat, lng=lng):
                self.fill(maps_lat=lat, maps_lng=lng)
                self.assertNotIn('geo', self.legal_service()['location'][0])

    def test_uploaded_logo_is_published_with_absolute_url(self):
        """Il logo caricato in Impostazioni Studio finisce nei dati strutturati."""
        logo = Image.objects.create(title='Logo', file=get_test_image_file('logo.png'))
        self.fill(logo=logo)

        service = self.legal_service()

        self.assertEqual(service['logo'], f'http://testserver{logo.file.url}')
        self.assertEqual(service['image'], service['logo'])

    def test_script_tag_in_a_field_cannot_close_the_json(self):
        """Un </script> in un campo resta testo e il JSON si rilegge identico."""
        name = 'Rossi & Figli </script><script>alert(1)</script><!--'
        self.fill(studio_name=name)

        rendered = self.render()

        self.assertEqual(rendered.count('<'), 2)  # apertura e chiusura del tag
        self.assertNotIn('&', rendered)
        self.assertEqual(self.legal_service()['name'], name)
