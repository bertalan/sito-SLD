"""Impostazioni dello STAGE locale: quelle di produzione, ma su http e isolate."""
import os

# Tutto ciò che può inviare email o contattare servizi esterni.
# Va scritto in os.environ prima dell'import: base.py carica un eventuale .env
# del repo e parte del codice legge le variabili direttamente da os.environ.
NEUTRALIZZATE = {
    "EMAIL_BACKEND": "django.core.mail.backends.console.EmailBackend",
    "EMAIL_HOST": "",
    "EMAIL_HOST_USER": "",
    "EMAIL_HOST_PASSWORD": "",
    "DEFAULT_FROM_EMAIL": "studio@stage.invalid",
    # demo, oppure live per provare il pagamento che non parte: qui PayPal è irraggiungibile
    "PAYMENT_MODE": os.environ.get("STAGE_PAYMENT_MODE", "demo"),
    "STRIPE_MODE": "off",
    "STRIPE_PUBLIC_KEY": "",
    "STRIPE_SECRET_KEY": "",
    "STRIPE_WEBHOOK_SECRET": "",
    "PAYPAL_MODE": "sandbox",
    "PAYPAL_CLIENT_ID": "",
    "PAYPAL_CLIENT_SECRET": "",
    "GOOGLE_CALENDAR_ICAL_URL": "",
    "GA4_MEASUREMENT_ID": "",
    "MATOMO_URL": "",
    "MATOMO_SITE_ID": "",
}
os.environ.update(NEUTRALIZZATE)

from sld_project.settings.production import *  # noqa: E402,F401,F403

# Di nuovo dopo l'import, nel caso esista un settings/local.py
globals().update(NEUTRALIZZATE)

SECRET_KEY = os.environ["SECRET_KEY"]
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
WAGTAILADMIN_BASE_URL = "http://localhost:8010"
# Qui la posta non deve partire
SILENCED_SYSTEM_CHECKS = ["sld_project.E002"]

# production.py forza HTTPS
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0

# Solo il DB dello STAGE, con un ruolo che non può leggere le tabelle degli altri
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": os.environ["STAGE_DB_HOST"],
        "NAME": "sld_stage",
        "USER": "sld_stage",
        "PASSWORD": os.environ["STAGE_DB_PASSWORD"],
        "CONN_MAX_AGE": 600,
    }
}

# Qui non c'è nginx: niente X-Forwarded-For, static e media li serve Django
RATELIMIT_IP_META_KEY = "REMOTE_ADDR"
ROOT_URLCONF = "stage.urls"
STATIC_ROOT = "/tmp/static"
MEDIA_ROOT = "/media"
PRIVATE_MEDIA_ROOT = "/private_media"

# Il codice è montato in sola lettura: i log vanno solo su console
LOGGING["handlers"].pop("file")  # noqa: F405
