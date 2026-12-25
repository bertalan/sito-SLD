"""
Guardia per i test: nessuna chiamata può uscire dal sito.
"""
import socket
from unittest.mock import patch


class NoExternalCallsMixin:
    """
    Blocca ogni collegamento di rete e fa fallire il test che ne tenta uno.

    Il sito intercetta gli errori dei fornitori: l'eccezione da sola non si
    vedrebbe, perciò i tentativi si contano alla fine del test.
    """

    def setUp(self):
        super().setUp()
        self.external_calls = []
        self.addCleanup(lambda: self.assertEqual(self.external_calls, []))

        def resolve(host, *args, **kwargs):
            refuse(host)

        def connect(_socket, address):
            refuse(address)

        def refuse(target):
            self.external_calls.append(target)
            raise OSError('Chiamata esterna bloccata dal test')

        for owner, name, guard in ((socket, 'getaddrinfo', resolve), (socket.socket, 'connect', connect)):
            block = patch.object(owner, name, guard)
            block.start()
            self.addCleanup(block.stop)
