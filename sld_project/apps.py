from django.apps import AppConfig


class SldProjectConfig(AppConfig):
    name = 'sld_project'

    def ready(self):
        from . import checks  # noqa: F401
