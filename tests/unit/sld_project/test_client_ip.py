"""
Indirizzo del cliente usato dai limiti di frequenza.

nginx scrive X-Real-IP da sé, mentre a X-Forwarded-For accoda l'indirizzo vero dopo
quello che ha mandato il cliente, che può essere inventato.
"""
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, override_settings

from django_ratelimit.core import is_ratelimited
from sld_project.ratelimit import get_client_ip


class ClientIpTest(SimpleTestCase):

    def request(self, **headers):
        return RequestFactory().post('/prenota/checkout/', **headers)

    def test_address_set_by_nginx(self):
        request = self.request(
            HTTP_X_FORWARDED_FOR='10.0.0.1, 203.0.113.7', HTTP_X_REAL_IP='203.0.113.7', REMOTE_ADDR='')

        self.assertEqual(get_client_ip(request), '203.0.113.7')

    def test_without_nginx(self):
        self.assertEqual(get_client_ip(self.request(REMOTE_ADDR='192.0.2.1')), '192.0.2.1')

    @override_settings(RATELIMIT_ENABLE=True)
    def test_invented_addresses_do_not_avoid_the_limit(self):
        self.addCleanup(cache.clear)
        limited = [
            is_ratelimited(
                self.request(HTTP_X_FORWARDED_FOR=f'10.0.0.{n}, 203.0.113.7',
                             HTTP_X_REAL_IP='203.0.113.7', REMOTE_ADDR=''),
                group='test_client_ip', key='ip', rate='2/h', increment=True)
            for n in range(3)
        ]

        self.assertEqual(limited, [False, False, True])
