"""Chi installa il sito da zero parte da testi neutri, non dal nome dello studio di oggi."""
import pytest
from django.core.management import call_command
from django.template import Context, Template
from wagtail.models import Page, Site

from home.models import HomePage
from services.models import ServiceArea
from sld_project.models import SiteSettings
from tests.factories import HomePageFactory, SiteSettingsFactory

pytestmark = pytest.mark.django_db


def footer_name():
    return Template('{% load seo_tags %}{% render_footer_studio_name %}').render(Context())


def test_footer_starts_as_studio_legale():
    HomePageFactory()
    assert footer_name() == '<span class="text-brand-gray-on-dark">STUDIO<br/>LEGALE</span>'


def test_third_row_can_stay_empty():
    HomePage(title='Home', slug='home', path='0001', depth=1).clean_fields(exclude=['content_type'])


def test_demo_data_command_creates_the_home():
    call_command('setup_demo_data')
    assert HomePage.objects.get().hero_txt_accent == ''
    assert 'ONOFRIO' not in footer_name()


def test_demo_data_icons_exist():
    """I nomi sono quelli di Lucide: con uno sbagliato l'icona non compare."""
    call_command('setup_demo_data')
    assert set(ServiceArea.objects.values_list('icon', flat=True)) == {
        'scale', 'users', 'file-text', 'briefcase', 'landmark', 'shield', 'coins', 'handshake'}


def test_demo_data_fills_the_studio_settings():
    call_command('setup_demo_data')
    assert SiteSettings.get_current().lawyer_name == 'Avv. Mario Rossi'


def test_demo_data_keeps_the_domain_and_the_settings_already_written():
    """Togliere la pagina di benvenuto di Wagtail non deve portarsi via il sito a cui è legata."""
    Site.objects.update(hostname='bianchi.example.com', port=443)
    SiteSettingsFactory(lawyer_name='Avv. Anna Bianchi')

    call_command('setup_demo_data')

    assert Site.objects.get().root_url == 'https://bianchi.example.com'
    assert Site.objects.get().root_page.specific == HomePage.objects.get()
    assert Page.objects.filter(depth=2).count() == 1
    assert SiteSettings.get_current().lawyer_name == 'Avv. Anna Bianchi'


def test_demo_data_creates_a_missing_site():
    Site.objects.all().delete()
    call_command('setup_demo_data')
    assert Site.objects.get().hostname == 'localhost'


def test_force_adds_only_what_is_missing(capsys):
    HomePageFactory(about_title='IL MIO TESTO')
    call_command('setup_demo_data')
    assert 'sovrascriv' not in capsys.readouterr().out
    assert not ServiceArea.objects.exists()

    call_command('setup_demo_data', '--force')
    assert HomePage.objects.get().about_title == 'IL MIO TESTO'
    assert ServiceArea.objects.exists()
