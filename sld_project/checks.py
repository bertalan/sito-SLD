"""
Controlli sulla configurazione di produzione. Girano con `manage.py check` e prima di
`migrate`, quindi un aggiornamento si ferma se la posta non è configurata.
"""
from urllib.parse import urlparse

from django.conf import settings
from django.core.checks import Error, Warning, register


@register()
def check_email(app_configs, **kwargs):
    """Gli avvisi allo studio e le conferme ai clienti devono partire davvero."""
    if settings.DEBUG:
        return []

    problems = []
    if settings.EMAIL_BACKEND.rsplit('.', 2)[-2] in ('console', 'dummy'):
        problems.append('EMAIL_BACKEND non invia le email')
    elif not settings.EMAIL_HOST:
        problems.append('manca EMAIL_HOST')
    if not settings.DEFAULT_FROM_EMAIL or '@example.' in settings.DEFAULT_FROM_EMAIL:
        problems.append('manca DEFAULT_FROM_EMAIL')

    if not problems:
        return []
    return [Error(
        f"La posta non è configurata: {', '.join(problems)}.",
        hint='Impostare le variabili nel file .env, poi provare con `manage.py test_email`.',
        id='sld_project.E002',
    )]



@register()
def check_payment_modes(app_configs, **kwargs):
    """Un valore sconosciuto vale "off": senza dirlo, nessun cliente potrebbe più pagare."""
    return [
        Error(
            f'{name} non è valida: usare sandbox, live oppure off.',
            hint='Correggerla nel file .env. Sulla riga del valore non ci vanno commenti.',
            id='sld_project.E003',
        )
        for name in ('STRIPE_MODE', 'PAYPAL_MODE')
        if getattr(settings, name).strip().lower() not in ('sandbox', 'live', 'off', '')
    ]


@register()
def check_admin_address(app_configs, **kwargs):
    """Wagtail lo usa per i link nelle sue email, come il recupero della password."""
    if settings.DEBUG or urlparse(settings.WAGTAILADMIN_BASE_URL).hostname not in (None, 'localhost'):
        return []
    return [Warning(
        "WAGTAILADMIN_BASE_URL non è l'indirizzo del sito: i link nelle email dell'admin non funzionano.",
        hint='Impostarla nel file .env, per esempio https://www.example.com',
        id='sld_project.W001',
    )]
