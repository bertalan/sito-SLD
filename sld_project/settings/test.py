"""
Settings for running tests.
Uses StaticFilesStorage instead of ManifestStaticFilesStorage
to avoid needing collectstatic before running tests.
"""
import atexit
import shutil
import tempfile

from .dev import *

# Override STORAGES to use simple storage without manifest
# ManifestStaticFilesStorage requires collectstatic to generate staticfiles.json
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# Faster password hashing for tests
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.MD5PasswordHasher',
]

# Disable rate limiting in tests
RATELIMIT_ENABLE = False

# Gli upload dei test vanno in cartelle temporanee, mai in quelle del progetto.
# Cartelle diverse per processo: i worker di pytest-xdist non si disturbano a vicenda.
MEDIA_ROOT = tempfile.mkdtemp(prefix='sld-test-media-')
PRIVATE_MEDIA_ROOT = tempfile.mkdtemp(prefix='sld-test-private-')
atexit.register(shutil.rmtree, MEDIA_ROOT, ignore_errors=True)
atexit.register(shutil.rmtree, PRIVATE_MEDIA_ROOT, ignore_errors=True)
