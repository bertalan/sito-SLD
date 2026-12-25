from django.db import migrations, models

# Vecchio default -> magenta del logo, che si legge anche come testo sul bianco
NEW_DEFAULTS = {
    'color_accent': ('#e91e63', '#cc0667'),
    'color_accent_hover': ('#be185d', '#99054d'),
}


def use_logo_magenta(apps, schema_editor):
    """Cambia solo i colori rimasti al vecchio default, non le scelte dello studio."""
    SiteSettings = apps.get_model('sld_project', 'SiteSettings')
    for field, (old, new) in NEW_DEFAULTS.items():
        SiteSettings.objects.filter(**{f'{field}__iexact': old}).update(**{field: new})


class Migration(migrations.Migration):

    dependencies = [
        ('sld_project', '0018_no_placeholder_defaults'),
    ]

    operations = [
        migrations.AlterField(
            model_name='sitesettings',
            name='color_accent',
            field=models.CharField(default='#cc0667', help_text='Magenta, lo stesso del logo: pulsanti, link e decorazioni (formato HEX: #000000)', max_length=7, verbose_name='Colore Accento'),
        ),
        migrations.AlterField(
            model_name='sitesettings',
            name='color_accent_hover',
            field=models.CharField(default='#99054d', help_text='Colore accento al passaggio del mouse, tipicamente più scuro (formato HEX: #000000)', max_length=7, verbose_name='Colore Accento Hover'),
        ),
        migrations.AlterField(
            model_name='sitesettings',
            name='color_gray',
            field=models.CharField(default='#525252', help_text='Grigio per testi secondari (formato HEX: #000000)', max_length=7, verbose_name='Colore Grigio'),
        ),
        # Tornando indietro i colori restano: non si distingue più chi ha
        # scelto il magenta da chi lo ha ricevuto qui, e il codice vecchio lo accetta
        migrations.RunPython(use_logo_magenta, migrations.RunPython.noop),
    ]
