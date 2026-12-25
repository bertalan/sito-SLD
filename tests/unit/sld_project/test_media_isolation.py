"""
I test non devono scrivere nelle cartelle dei file caricati del progetto.
"""
from pathlib import Path

from django.conf import settings
from django.core.files.storage import default_storage
from django.test import SimpleTestCase

from sld_project.private_files import private_storage


class MediaIsolationTest(SimpleTestCase):

    def test_storages_are_outside_project(self):
        """Gli upload dei test, pubblici e privati, finiscono in cartelle temporanee."""
        project_root = Path(settings.BASE_DIR).resolve()

        for storage in (default_storage, private_storage()):
            root = Path(storage.location).resolve()
            with self.subTest(root):
                self.assertFalse(
                    root.is_relative_to(project_root),
                    f"I test scrivono nel progetto: {root}"
                )
