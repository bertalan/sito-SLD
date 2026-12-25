"""
Le anteprime sui social non sono garantite per WebP: qualunque sia il formato
caricato, og:image e twitter:image indicano un JPEG. Gli SVG restano com'erano.
"""
from bs4 import BeautifulSoup
from django.core.cache import cache
from django.test import TestCase
from wagtail.images.models import Image
from wagtail.images.tests.utils import get_test_image_file_svg, get_test_image_file_webp
from wagtail.models import Site

from sld_project.models import SiteSettings
from tests.factories import ArticlePageFactory


class SocialImageTest(TestCase):

    def setUp(self):
        cache.clear()  # le rese in cache si ritrovano per id, che tra un test e l'altro si ripete
        self.article = ArticlePageFactory()
        self.studio = SiteSettings.for_site(Site.objects.get(is_default_site=True))

    def soup(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return BeautifulSoup(response.content, 'html.parser')

    def social_images(self, url):
        soup = self.soup(url)
        return [
            soup.find('meta', property='og:image')['content'],
            soup.find('meta', attrs={'name': 'twitter:image'})['content'],
        ]

    def test_webp_cover_is_shared_as_jpeg_and_shown_as_webp(self):
        self.article.cover_image = Image.objects.create(
            title='Copertina', file=get_test_image_file_webp())
        self.article.save()

        for image in self.social_images(self.article.url):
            self.assertRegex(image, r'\.jpg$')
        self.assertTrue(self.soup(self.article.url).select('img[src$=".webp"]'))

    def test_webp_default_image_is_shared_as_jpeg(self):
        self.studio.default_social_image = Image.objects.create(
            title='Social', file=get_test_image_file_webp())
        self.studio.save()

        for url in ('/', self.article.url):
            for image in self.social_images(url):
                with self.subTest(url=url):
                    self.assertRegex(image, r'\.jpg$')

    def test_svg_images_do_not_break_the_pages(self):
        svg = Image.objects.create(title='Logo', file=get_test_image_file_svg())
        self.studio.logo = self.studio.default_social_image = svg
        self.studio.save()
        self.article.cover_image = svg
        self.article.save()

        for url in ('/', self.article.url):
            for image in self.social_images(url):
                with self.subTest(url=url):
                    self.assertRegex(image, r'\.svg$')
