"""URL del sito più static e media, che sul LIVE serve nginx."""
from django.conf import settings
from django.urls import re_path
from django.views.static import serve

from sld_project.urls import *  # noqa: F401,F403
from sld_project.urls import urlpatterns as url_del_sito

urlpatterns = [
    re_path(r"^static/(?P<path>.*)$", serve, {"document_root": settings.STATIC_ROOT}),
    re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
] + url_del_sito
