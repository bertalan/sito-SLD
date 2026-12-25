"""Pagine 403 e 500: in italiano, con l'email di Impostazioni Studio e senza bisogno del database."""
from base64 import b64encode
from unittest.mock import patch

import pytest
from django.db import OperationalError
from django.test import Client, RequestFactory

from sld_project import views
from tests.factories import SiteSettingsFactory

pytestmark = pytest.mark.django_db

EMAIL = 'info@bianchi.example.com'
VIEWS = [views.custom_403_view, views.custom_500_view]


def page(view):
    return view(RequestFactory().get('/')).content.decode()


@pytest.mark.parametrize('view', VIEWS)
def test_report_link_uses_the_studio_address(view):
    SiteSettingsFactory(email=EMAIL)
    html = page(view)
    assert f'data-email="{b64encode(EMAIL.encode()).decode()}"' in html
    assert '@' not in html.replace('lucide@latest', '')


@pytest.mark.parametrize('view', VIEWS)
def test_no_report_link_without_an_address(view):
    SiteSettingsFactory(email='')
    assert 'report-error' not in page(view)


def test_server_error_page_works_without_the_database():
    with patch('django.db.backends.base.base.BaseDatabaseWrapper.cursor', side_effect=OperationalError):
        response = views.custom_500_view(RequestFactory().get('/'))
    assert response.status_code == 500
    assert 'ERRORE DEL SERVER' in response.content.decode()


def test_expired_form_gets_the_italian_page():
    response = Client(enforce_csrf_checks=True).post('/prenota/checkout/', {})
    assert response.status_code == 403
    assert 'la sessione potrebbe essere scaduta' in response.content.decode()
