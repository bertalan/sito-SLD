"""
Test per la migrazione 0002: colonne rimaste da una versione vecchia di
ContactPage, assenti dal modello ma NOT NULL sul database.
"""
from importlib import import_module
from types import SimpleNamespace
from unittest import skipUnless

from django.apps import apps
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from contact.models import ContactPage
from sld_project.tests import setup_wagtail_home

migration = import_module('contact.migrations.0002_colonne_residue_nullable')

TABLE = ContactPage._meta.db_table


class FakePostgresEditor:
    """Schema editor che legge il DB dei test ma annota l'SQL senza eseguirlo."""

    def __init__(self):
        self.connection = SimpleNamespace(
            vendor='postgresql',
            cursor=connection.cursor,
            introspection=connection.introspection,
        )
        self.executed = []

    def quote_name(self, name):
        return f'"{name}"'

    def execute(self, sql, params=()):
        self.executed.append(sql)


def add_leftover_column(name):
    """Colonna NOT NULL senza valore predefinito, come sul LIVE."""
    with connection.cursor() as cursor:
        # SQLite accetta una nuova colonna NOT NULL solo con un valore predefinito
        cursor.execute(
            f"ALTER TABLE {TABLE} ADD COLUMN {name} varchar(300) NOT NULL DEFAULT 'Via Vecchia 1'"
        )
        if connection.vendor == 'postgresql':
            cursor.execute(f'ALTER TABLE {TABLE} ALTER COLUMN {name} DROP DEFAULT')


def not_null_columns():
    with connection.cursor() as cursor:
        description = connection.introspection.get_table_description(cursor, TABLE)
    return {column.name for column in description if not column.null_ok}


class LeftoverColumnsTest(TestCase):
    """Scelta delle colonne e SQL prodotto: valgono su ogni database."""

    def run_migration(self):
        editor = FakePostgresEditor()
        migration.drop_leftover_not_null(apps, editor)
        return editor.executed

    def test_clean_database_is_untouched(self):
        """Senza colonne in più non si esegue nulla."""
        self.assertEqual(self.run_migration(), [])

    def test_only_columns_outside_the_model_are_changed(self):
        """Il NOT NULL si toglie solo alle colonne che il modello non conosce."""
        add_leftover_column('address_lecce')
        add_leftover_column('pec')

        self.assertCountEqual(self.run_migration(), [
            f'ALTER TABLE "{TABLE}" ALTER COLUMN "address_lecce" DROP NOT NULL',
            f'ALTER TABLE "{TABLE}" ALTER COLUMN "pec" DROP NOT NULL',
        ])

    def test_leftover_column_already_nullable_is_skipped(self):
        """Una colonna in più che accetta già NULL non va toccata."""
        with connection.cursor() as cursor:
            cursor.execute(f'ALTER TABLE {TABLE} ADD COLUMN note varchar(300) NULL')

        self.assertEqual(self.run_migration(), [])

    def test_other_databases_are_untouched(self):
        """L'SQL è di PostgreSQL: su SQLite la migrazione non fa niente."""
        editor = FakePostgresEditor()
        editor.connection.vendor = 'sqlite'
        add_leftover_column('pec')

        migration.drop_leftover_not_null(apps, editor)

        self.assertEqual(editor.executed, [])


@skipUnless(connection.vendor == 'postgresql', 'ALTER COLUMN richiede PostgreSQL')
class LeftoverColumnsPostgresTest(TestCase):
    """La migrazione vera, su PostgreSQL."""

    def setUp(self):
        self.home = setup_wagtail_home()

    def run_migration(self):
        # Chiude i vincoli rimandati: con righe in sospeso ALTER TABLE fallisce
        connection.check_constraints()
        with connection.schema_editor() as editor:
            migration.drop_leftover_not_null(apps, editor)

    def add_contact_page(self, slug):
        page = ContactPage(title='Contatti', slug=slug)
        self.home.add_child(instance=page)
        return page

    def test_contact_page_can_be_created_again(self):
        """Prima della migrazione la creazione fallisce, dopo riesce."""
        existing_not_null = not_null_columns()
        old_page = self.add_contact_page('contatti')
        connection.check_constraints()
        add_leftover_column('address_lecce')

        with self.assertRaisesMessage(IntegrityError, 'address_lecce'):
            with transaction.atomic():
                self.add_contact_page('nuova')
        self.home.refresh_from_db()

        self.run_migration()
        # Una seconda esecuzione non deve dare errori
        self.run_migration()

        new_page = self.add_contact_page('nuova')

        # Il modello resta com'era e il dato vecchio non si perde
        self.assertEqual(not_null_columns(), existing_not_null)
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT page_ptr_id, address_lecce FROM {TABLE}')
            self.assertEqual(
                dict(cursor.fetchall()),
                {old_page.pk: 'Via Vecchia 1', new_page.pk: None},
            )
