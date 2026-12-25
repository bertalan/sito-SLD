"""
Colori del sito: si impostano solo in Impostazioni Studio e restano leggibili.
"""
import colorsys
import re
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, connection
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from sld_project.colors import contrast
from sld_project.models import SiteSettings
from sld_project.tests import setup_wagtail_home
from tests.factories import SiteSettingsFactory

MIN = 4.5
COLOR_FIELDS = [f.name for f in SiteSettings._meta.fields if f.name.startswith('color_')]


def default(field):
    return SiteSettings._meta.get_field(field).default


def hue(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return colorsys.rgb_to_hls(*channels)[0] * 360


class ContrastTest(SimpleTestCase):

    def test_known_ratios(self):
        """Valori di riferimento WCAG, uguali a quelli misurati da axe."""
        self.assertEqual(contrast('#000000', '#ffffff'), 21)
        self.assertAlmostEqual(contrast('#e91e63', '#ffffff'), 4.34, delta=0.01)
        self.assertAlmostEqual(contrast('#FFFFFF', '#e91e63'), 4.34, delta=0.01)
        self.assertAlmostEqual(contrast('#525252', '#1a1a1a'), 2.22, delta=0.01)


class BrandColorsTest(SimpleTestCase):

    def test_default_accent_is_the_magenta_of_the_logo(self):
        self.assertEqual(default('color_accent'), '#cc0667')
        self.assertEqual(default('color_accent_hover'), '#99054d')

    def test_empty_field_falls_back_to_model_default(self):
        """Il valore di riserva è quello del campo, non una seconda costante."""
        colors = SiteSettings(**{field: '' for field in COLOR_FIELDS}).get_brand_colors()

        for field in COLOR_FIELDS:
            self.assertEqual(colors[field.replace('color_', 'brand-').replace('_', '-')],
                             default(field))

    def test_variants_for_dark_backgrounds_are_readable_and_keep_the_hue(self):
        for accent in (default('color_accent'), '#005a9c', '#1b5e20'):
            with self.subTest(accent=accent):
                colors = SiteSettings(color_accent=accent).get_brand_colors()

                for background in ('brand-black', 'brand-dark'):
                    for text in ('brand-accent-on-dark', 'brand-gray-on-dark'):
                        self.assertGreaterEqual(contrast(colors[text], colors[background]), MIN)
                self.assertAlmostEqual(hue(colors['brand-accent-on-dark']), hue(accent), delta=2)

    def test_dark_variant_follows_the_chosen_dark_color(self):
        darker = SiteSettings(color_dark='#000000', color_black='#000000').get_brand_colors()
        lighter = SiteSettings(color_dark='#333333').get_brand_colors()

        self.assertGreaterEqual(contrast(lighter['brand-accent-on-dark'], '#333333'), MIN)
        self.assertNotEqual(darker['brand-accent-on-dark'], lighter['brand-accent-on-dark'])

    def test_muted_gray_is_lighter_but_still_readable(self):
        colors = SiteSettings().get_brand_colors()

        self.assertGreaterEqual(contrast(colors['brand-gray-muted'], colors['brand-silver']), MIN)
        self.assertLess(contrast(colors['brand-gray-muted'], colors['brand-silver']),
                        contrast(colors['brand-gray'], colors['brand-silver']))

    def test_value_that_is_not_hex_does_not_break_pages(self):
        """Prima dei controlli in admin il campo accettava qualunque testo."""
        colors = SiteSettings(color_accent='red', color_gray='#555').get_brand_colors()

        self.assertEqual(colors['brand-accent'], 'red')
        self.assertEqual(colors['brand-accent-on-dark'], 'red')


class ColorValidationTest(TestCase):

    def setUp(self):
        setup_wagtail_home()
        self.studio = SiteSettings.get_current()

    def errors(self, **colors):
        for field, value in colors.items():
            setattr(self.studio, field, value)
        try:
            self.studio.clean()
        except ValidationError as error:
            return error.message_dict
        return {}

    def test_default_colors_are_accepted(self):
        SiteSettings().clean()

    def test_light_text_is_refused_naming_color_and_ratio(self):
        errors = self.errors(color_accent='#e91e63')

        self.assertEqual(list(errors), ['color_accent'])
        message = errors['color_accent'][0]
        for part in ('Colore Accento', '#e91e63', 'Colore Bianco', '4,34', '4,5'):
            self.assertIn(part, message)

    def test_every_pair_used_in_the_pages_is_checked(self):
        # Il grigio di Tailwind passa sul bianco (4,83) ma non sull'argento (4,43)
        self.assertIn('Colore Argento', self.errors(color_gray='#6b7280')['color_gray'][0])
        self.assertIn('color_accent_hover', self.errors(color_accent_hover='#ff66aa'))

    def test_darker_background_is_refused_too(self):
        """Se cambia lo sfondo, l'errore sta sullo sfondo e non sul testo."""
        self.assertIn('color_silver', self.errors(color_silver='#999999'))

    def test_format_is_checked(self):
        for value in ('red', '#fff', 'cc0667', '#gg0667'):
            with self.subTest(value=value):
                self.assertIn('HEX', self.errors(color_accent=value)['color_accent'][0])

    def test_colors_saved_before_the_check_do_not_block_other_settings(self):
        SiteSettings.objects.filter(pk=self.studio.pk).update(
            color_accent='#E91E63', color_gray='#6b7280', color_accent_hover='pink')
        self.studio.refresh_from_db()
        self.studio.phone = '+39 0832 000000'

        self.assertEqual(self.errors(), {})
        # Riscritto uguale, solo in minuscolo, non è una scelta nuova
        self.assertEqual(self.errors(color_accent='#e91e63'), {})


class ColorPanelTest(TestCase):
    """Il pannello in Impostazioni Studio, usato come lo usa lo studio."""

    def setUp(self):
        setup_wagtail_home()
        self.studio = SiteSettingsFactory()
        self.client.force_login(get_user_model().objects.create_superuser(
            'studio', 'studio@example.com', 'password'))
        self.url = reverse('wagtailsettings:edit', args=[
            'sld_project', 'sitesettings', self.studio.site_id])

    def save(self, **changes):
        form = self.client.get(self.url).context['form']
        data = {name: form[name].value() or '' for name in form.fields}
        return self.client.post(self.url, {**data, **changes})

    def test_all_color_fields_are_in_the_colors_panel(self):
        panel = next(p for p in SiteSettings.panels if 'Colori' in str(p.heading))

        self.assertEqual({child.field_name for child in panel.children}, set(COLOR_FIELDS))
        self.assertContains(self.client.get(self.url), panel.help_text)

    def test_readable_color_is_saved(self):
        self.save(color_accent='#005a9c')

        self.studio.refresh_from_db()
        self.assertEqual(self.studio.color_accent, '#005a9c')

    def test_unreadable_color_is_refused_with_the_reason(self):
        response = self.save(color_accent='#ff99cc')

        self.assertContains(response, 'serve almeno 4,5')
        self.studio.refresh_from_db()
        self.assertEqual(self.studio.color_accent, default('color_accent'))


class ColorsInPagesTest(TestCase):

    def setUp(self):
        setup_wagtail_home()

    def assertUsesOnlyStudioColors(self, response, status=200):
        html = response.content.decode()
        self.assertEqual(response.status_code, status)
        for value in self.chosen.values():
            self.assertIn(value, html)
        for field in self.chosen:
            self.assertNotIn(default(field), html)

    def test_changing_colors_changes_every_page(self):
        """Pagine, menu, banner, pannello di accessibilità e pagina 403."""
        self.chosen = {
            'color_black': '#101820', 'color_dark': '#202830', 'color_gray': '#404850',
            'color_silver': '#f0f4f8', 'color_white': '#fefefe',
            'color_accent': '#005a9c', 'color_accent_hover': '#003f6d',
        }
        studio = SiteSettings.get_current()
        for field, value in self.chosen.items():
            setattr(studio, field, value)
        studio.save()

        for url in ('/', '/prenota/', '/privacy/', '/search/'):
            with self.subTest(url=url):
                self.assertUsesOnlyStudioColors(self.client.get(url))
        self.assertUsesOnlyStudioColors(self.client.get('/pagina-inesistente/'), 404)
        with patch('booking.views.BookingView.get_context_data', side_effect=PermissionDenied):
            self.assertUsesOnlyStudioColors(self.client.get('/prenota/'), 403)

    def test_error_page_works_without_database(self):
        client = Client(raise_request_exception=False)
        with patch.object(connection, 'cursor', side_effect=OperationalError('DB spento')):
            response = client.get('/')

        self.assertContains(response, 'ERRORE DEL SERVER', status_code=500)


class NoHardcodedColorsTest(SimpleTestCase):

    # Le email non vedono le variabili CSS; l'admin usa i colori di Wagtail
    EXCLUDED = ('/migrations/', '/tests.py', '/security_tests/',
                'booking/email_service.py', 'booking/templates/booking/admin/')
    OLD_DEFAULTS = ('#e91e63', '#be185d')

    def test_brand_colors_live_only_in_the_model_defaults(self):
        colors = {default(field) for field in COLOR_FIELDS} | set(self.OLD_DEFAULTS)
        as_rgb = [r'\s*,\s*'.join(str(int(c[i:i + 2], 16)) for i in (1, 3, 5)) for c in colors]
        # pink, rose e fuchsia: i rosa già pronti di Tailwind
        pattern = re.compile('|'.join([*colors, *as_rgb, r'\b(?:pink|rose|fuchsia)-\d+']), re.I)

        found = []
        for app in apps.get_app_configs():
            if Path(app.path).parent != Path(settings.BASE_DIR):
                continue
            for path in Path(app.path).rglob('*'):
                name = path.relative_to(settings.BASE_DIR).as_posix()
                if path.suffix not in ('.html', '.py', '.css', '.js') \
                        or any(part in name for part in self.EXCLUDED):
                    continue
                text = path.read_text(encoding='utf-8')
                if name == 'sld_project/models.py':
                    text = re.sub(r'default="#\w{6}"', '', text)
                found += [f'{name}: {match}' for match in pattern.findall(text)]

        self.assertEqual(found, [])


class AccentMigrationTest(TestCase):

    def migrate(self, **colors):
        setup_wagtail_home()
        studio = SiteSettings.get_current()
        SiteSettings.objects.filter(pk=studio.pk).update(**colors)
        migration = import_module('sld_project.migrations.0019_accent_color_of_the_logo')
        migration.use_logo_magenta(apps, None)
        studio.refresh_from_db()
        return studio.color_accent, studio.color_accent_hover

    def test_old_defaults_become_the_magenta_of_the_logo(self):
        self.assertEqual(self.migrate(color_accent='#E91E63', color_accent_hover='#be185d'),
                         ('#cc0667', '#99054d'))

    def test_choices_of_the_studio_are_kept(self):
        self.assertEqual(self.migrate(color_accent='#005a9c', color_accent_hover='#BE185D'),
                         ('#005a9c', '#99054d'))
        self.assertEqual(self.migrate(color_accent='#e91e63', color_accent_hover='#003f6d'),
                         ('#cc0667', '#003f6d'))
