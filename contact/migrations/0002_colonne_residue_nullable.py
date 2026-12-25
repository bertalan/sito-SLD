from django.db import migrations


def drop_leftover_not_null(apps, schema_editor):
    """
    Toglie il NOT NULL alle colonne di contact_contactpage assenti dal modello.

    Sul LIVE sono i resti di una versione vecchia della pagina: Django non le
    compila e creare una nuova pagina contatti fallisce. I dati restano.
    """
    connection = schema_editor.connection
    if connection.vendor != 'postgresql':
        return

    model = apps.get_model('contact', 'ContactPage')
    table = model._meta.db_table
    known = {field.column for field in model._meta.local_concrete_fields}

    with connection.cursor() as cursor:
        columns = connection.introspection.get_table_description(cursor, table)

    for column in columns:
        if column.name not in known and not column.null_ok:
            schema_editor.execute(
                f'ALTER TABLE {schema_editor.quote_name(table)} '
                f'ALTER COLUMN {schema_editor.quote_name(column.name)} DROP NOT NULL'
            )


class Migration(migrations.Migration):

    dependencies = [
        ('contact', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(drop_leftover_not_null, migrations.RunPython.noop),
    ]
