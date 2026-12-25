"""
Le configurazioni nginx del repo: nginx.conf e l'esempio stampato da 1_install.sh.
"""
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

CONFIGS = ('nginx.conf', 'scripts/1_install.sh')


class NginxConfigTest(SimpleTestCase):

    def assertInConfigs(self, regex):
        for name in CONFIGS:
            with self.subTest(name, regex=regex):
                self.assertRegex((Path(settings.BASE_DIR) / name).read_text(), regex)

    def test_client_files_are_blocked(self):
        """^~: altrimenti vincerebbe un'eventuale regola con espressione regolare."""
        for path in ('/media/appointments/', '/media/domiciliazioni/', '/private_media/'):
            self.assertInConfigs(rf'location \^~ {path} {{ return 404; }}')

    def test_static_alias_is_static_root(self):
        folder = Path(settings.STATIC_ROOT).name

        self.assertInConfigs(rf'location /static/ {{\s+alias [/\w]+/{folder}/;')

    def test_client_address_cannot_be_invented(self):
        """X-Real-IP è l'indirizzo su cui si basano i limiti di frequenza."""
        self.assertInConfigs(r'proxy_set_header X-Real-IP \$remote_addr;')
