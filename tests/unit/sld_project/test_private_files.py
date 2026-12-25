"""
Allegati di prenotazioni e domiciliazioni: fuori da /media/ e scaricabili solo
dall'admin, da chi può vedere la prenotazione o la domiciliazione.
"""
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from tests.factories import (
    PDF_BYTES,
    AppointmentAttachmentFactory,
    DomiciliazioniDocumentFactory,
)


def _admin_user(*codenames):
    """Utente che entra nell'admin Wagtail con i soli permessi indicati."""
    user = User.objects.create_user('collaboratore', password='x')
    user.user_permissions.set(
        Permission.objects.filter(codename__in=['access_admin', *codenames])
    )
    return user


class PrivateFileTestMixin:
    """Gli stessi controlli per i due modelli con allegati."""
    factory = None
    url_name = None
    edit_url_name = None
    parent_attr = None
    view_permission = None
    change_permission = None
    other_permission = None

    def setUp(self):
        self.attachment = self.factory(original_filename='atto.pdf')
        self.url = reverse(self.url_name, args=[self.attachment.pk])

    def assertDenied(self, response):
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse('wagtailadmin_home')))

    # Archiviazione

    def test_file_is_stored_outside_public_media(self):
        path = Path(self.attachment.file.path).resolve()

        self.assertTrue(path.is_file())
        self.assertTrue(path.is_relative_to(Path(settings.PRIVATE_MEDIA_ROOT).resolve()))
        self.assertFalse(path.is_relative_to(Path(settings.MEDIA_ROOT).resolve()))
        self.assertFalse((Path(settings.MEDIA_ROOT) / self.attachment.file.name).exists())

    def test_file_is_readable_only_by_the_site_user(self):
        path = Path(self.attachment.file.path)

        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_storage_has_no_public_url(self):
        with self.assertRaises(ValueError):
            self.attachment.file.storage.url(self.attachment.file.name)

    def test_migrations_do_not_contain_the_folder(self):
        """Lo storage resta un callable: nelle migrazioni non finiscono percorsi."""
        field = self.attachment._meta.get_field('file')

        self.assertTrue(callable(field.deconstruct()[3]['storage']))

    # Collegamenti

    def test_file_links_point_to_the_admin_view(self):
        self.assertEqual(self.attachment.file.url, self.url)
        self.assertIn(f'href="{self.url}"', str(self.attachment))

    def test_unsaved_attachment_has_no_link(self):
        self.attachment.pk = None

        self.assertEqual(self.attachment.file.url, '')

    def test_edit_page_links_to_the_admin_view(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        parent = getattr(self.attachment, self.parent_attr)

        response = self.client.get(reverse(self.edit_url_name, args=[parent.pk]))

        self.assertContains(response, f'href="{self.url}"')
        self.assertNotContains(response, f'/media/{self.attachment.file.name}')

    # Permessi

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(self.url)

        self.assertRedirects(
            response, f"{reverse('wagtailadmin_login')}?next={self.url}"
        )

    def test_admin_user_without_permission_is_denied(self):
        self.client.force_login(_admin_user(self.other_permission))

        self.assertDenied(self.client.get(self.url))

    def test_permission_without_admin_access_is_denied(self):
        user = User.objects.create_user('cliente')
        user.user_permissions.set(Permission.objects.filter(codename=self.view_permission))
        self.client.force_login(user)

        self.assertDenied(self.client.get(self.url))

    def test_view_or_change_permission_is_enough(self):
        for codename in (self.view_permission, self.change_permission):
            with self.subTest(codename):
                User.objects.filter(username='collaboratore').delete()
                self.client.force_login(_admin_user(codename))

                response = self.client.get(self.url)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(b''.join(response.streaming_content), PDF_BYTES)

    # Risposta

    @override_settings(SECURE_CONTENT_TYPE_NOSNIFF=False)
    def test_download_headers(self):
        self.client.force_login(User.objects.create_superuser('admin'))

        response = self.client.get(self.url)

        self.assertEqual(response['Content-Disposition'], 'attachment; filename="atto.pdf"')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('no-store', response['Cache-Control'])

    def test_unsafe_original_filename(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        for name, expected in [
            ('memoria perché.pdf', "attachment; filename*=utf-8''memoria%20perch%C3%A9.pdf"),
            ('../../etc/atto.pdf', 'attachment; filename="atto.pdf"'),
            ('a"; filename="b.exe', r'attachment; filename="a\"; filename=\"b.exe"'),
            ('a\r\nSet-Cookie: x=1', "attachment; filename*=utf-8''a%0D%0ASet-Cookie%3A%20x%3D1"),
        ]:
            with self.subTest(name):
                type(self.attachment).objects.update(original_filename=name)

                response = self.client.get(self.url)

                self.assertEqual(response['Content-Disposition'], expected)
                self.assertNotIn('Set-Cookie', response)

    def test_file_added_from_admin_has_no_original_filename(self):
        """Dall'admin il nome originale resta vuoto: si usa quello del file."""
        self.client.force_login(User.objects.create_superuser('admin'))
        type(self.attachment).objects.update(original_filename='')

        response = self.client.get(self.url)

        name = Path(self.attachment.file.name).name
        self.assertEqual(response['Content-Disposition'], f'attachment; filename="{name}"')

    # Cancellazione

    def delete(self, objects):
        with self.captureOnCommitCallbacks(execute=True):
            objects.delete()

    def test_deleting_the_attachment_deletes_the_file(self):
        path = Path(self.attachment.file.path)
        other = self.factory(original_filename='altro.pdf')

        self.delete(self.attachment)

        self.assertFalse(path.exists())
        self.assertTrue(Path(other.file.path).exists())

    def test_deleting_the_parent_deletes_all_its_files(self):
        for queryset in (False, True):
            with self.subTest(queryset=queryset):
                first = self.factory(original_filename='atto.pdf')
                parent = getattr(first, self.parent_attr)
                second = self.factory(original_filename='procura.pdf', **{self.parent_attr: parent})

                self.delete(type(parent).objects.filter(pk=parent.pk) if queryset else parent)

                self.assertFalse(Path(first.file.path).exists())
                self.assertFalse(Path(second.file.path).exists())
                self.assertTrue(Path(self.attachment.file.path).exists())

    def test_admin_deletes_the_files(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        for bulk in (False, True):
            with self.subTest(bulk=bulk):
                attachment = self.factory(original_filename='atto.pdf')
                parent = getattr(attachment, self.parent_attr)
                url = reverse(self.edit_url_name.replace(':edit', ':delete'), args=[parent.pk])
                if bulk:
                    url = reverse('wagtail_bulk_action', args=[
                        parent._meta.app_label, parent._meta.model_name, 'delete'])
                    url += f'?id={parent.pk}'

                with self.captureOnCommitCallbacks(execute=True):
                    self.client.post(url)

                self.assertFalse(type(parent).objects.filter(pk=parent.pk).exists())
                self.assertFalse(Path(attachment.file.path).exists())

    def test_files_moved_to_another_parent_survive(self):
        """
        Richiesta ripetuta: gli allegati nuovi passano alla prima, il doppione resta
        alla seconda, che si cancella.
        """
        model = type(self.attachment)
        repeated = getattr(self.attachment, self.parent_attr)
        duplicate = self.factory(original_filename='copia.pdf', **{self.parent_attr: repeated})
        first = self.factory(original_filename='copia.pdf')

        with self.captureOnCommitCallbacks(execute=True):
            model.objects.filter(pk=self.attachment.pk).update(
                **{self.parent_attr: getattr(first, self.parent_attr)})
            repeated.delete()

        self.assertFalse(Path(duplicate.file.path).exists())
        for kept in (self.attachment, first):
            kept.refresh_from_db()
            self.assertEqual(getattr(kept, self.parent_attr), getattr(first, self.parent_attr))
            self.assertEqual(Path(kept.file.path).read_bytes(), PDF_BYTES)

    def test_cancelled_deletion_keeps_the_file(self):
        """Se il database annulla la cancellazione il file deve esserci ancora."""
        with self.assertRaises(RuntimeError), self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                getattr(self.attachment, self.parent_attr).delete()
                raise RuntimeError

        self.assertTrue(Path(self.attachment.file.path).exists())
        self.assertTrue(type(self.attachment).objects.filter(pk=self.attachment.pk).exists())

    def test_missing_file_does_not_stop_the_deletion(self):
        for name in ('assente.pdf', '../fuori.pdf', ''):
            with self.subTest(name):
                attachment = self.factory()
                type(attachment).objects.filter(pk=attachment.pk).update(file=name)

                self.delete(getattr(attachment, self.parent_attr))

                self.assertFalse(type(attachment).objects.filter(pk=attachment.pk).exists())

    def test_disk_error_does_not_stop_the_deletion(self):
        attachment = self.factory(original_filename='procura Rossi.pdf')
        path = attachment.file.path

        with patch('os.remove', side_effect=PermissionError(13, 'Permission denied', path)), \
                self.assertLogs('sld_project', 'ERROR') as logs:
            self.delete(getattr(attachment, self.parent_attr))

        self.assertFalse(type(attachment).objects.filter(pk=attachment.pk).exists())
        # Quale file è rimasto, senza il nome scelto dal cliente
        self.assertIn(f'n. {attachment.pk} non cancellato: PermissionError', logs.output[0])
        self.assertNotIn('Rossi', logs.output[0])

    # File assenti

    def test_unknown_attachment_is_404(self):
        self.client.force_login(User.objects.create_superuser('admin'))

        response = self.client.get(reverse(self.url_name, args=[self.attachment.pk + 1]))

        self.assertEqual(response.status_code, 404)

    def test_missing_file_is_404(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        outside = Path(f'{settings.PRIVATE_MEDIA_ROOT}-fuori.pdf')
        outside.write_bytes(PDF_BYTES)
        self.addCleanup(outside.unlink)
        # Un file rimasto nella vecchia posizione non viene servito
        public = Path(settings.MEDIA_ROOT) / 'vecchio.pdf'
        public.write_bytes(PDF_BYTES)
        self.addCleanup(public.unlink)

        for name in ['assente.pdf', '', f'../{outside.name}', str(outside), 'vecchio.pdf']:
            with self.subTest(name):
                type(self.attachment).objects.update(file=name)

                self.assertEqual(self.client.get(self.url).status_code, 404)


class AppointmentAttachmentFileTest(PrivateFileTestMixin, TestCase):
    factory = AppointmentAttachmentFactory
    url_name = 'booking_appointmentattachment_file'
    edit_url_name = 'wagtailsnippets_booking_appointment:edit'
    parent_attr = 'appointment'
    view_permission = 'view_appointment'
    change_permission = 'change_appointment'
    other_permission = 'change_domiciliazionisubmission'


class DomiciliazioniDocumentFileTest(PrivateFileTestMixin, TestCase):
    factory = DomiciliazioniDocumentFactory
    url_name = 'domiciliazioni_domiciliazionidocument_file'
    edit_url_name = 'wagtailsnippets_domiciliazioni_domiciliazionisubmission:edit'
    parent_attr = 'submission'
    view_permission = 'view_domiciliazionisubmission'
    change_permission = 'change_domiciliazionisubmission'
    other_permission = 'change_appointment'

    def test_django_admin_links_to_the_admin_view(self):
        self.client.force_login(User.objects.create_superuser('admin'))
        page = reverse(
            'admin:domiciliazioni_domiciliazionisubmission_change',
            args=[self.attachment.submission_id],
        )

        self.assertContains(self.client.get(page), f'href="{self.url}"')
