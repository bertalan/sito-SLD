"""Chi installa il sito da zero parte da testi neutri, non dal nome dello studio di oggi."""
import pytest
from django.core.management import call_command
from django.template import Context, Template

from home.models import HomePage
from tests.factories import HomePageFactory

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
