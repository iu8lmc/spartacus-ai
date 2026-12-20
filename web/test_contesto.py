import json
import unittest
from unittest.mock import patch

from spartacus_chat import Gestore


class Contesto(unittest.TestCase):
    def setUp(self):
        self.g = object.__new__(Gestore)
        self.g.path = "/v1/chat/completions"
        self.g.veloce, self.g.lungo = "rapido", "esteso"
        p = patch("spartacus_chat.http.client.HTTPConnection")
        self.conn = p.start().return_value
        self.addCleanup(p.stop)
        self.r = self.conn.getresponse.return_value
        self.r.status = 200

    def scegli(self, testo, **opzioni):
        messaggi = [{"role": "system", "content": "Italiano"},
                    {"role": "user", "content": testo}]
        corpo, lunga = self.g._scegli(json.dumps(dict(messages=messaggi, **opzioni)).encode())
        dati = json.loads(corpo)
        self.assertEqual(dati["messages"], messaggi)
        self.assertEqual(dati["model"], "esteso" if lunga else "rapido")
        return lunga

    def test_breve(self):
        self.assertFalse(self.scegli("ciao"))
        self.conn.request.assert_not_called()

    def test_conteggio_e_risposta(self):
        self.r.read.return_value = b'{"input_tokens":12000}'
        self.assertFalse(self.scegli("è" * 10000, max_tokens=2048))
        richiesta = json.loads(self.conn.request.call_args.args[2])
        self.assertEqual(richiesta["system"], "Italiano")
        self.assertEqual(len(richiesta["messages"]), 1)
        self.assertTrue(self.scegli("è" * 10000, max_completion_tokens=5000))

    def test_timeout(self):
        self.conn.getresponse.side_effect = TimeoutError()
        self.assertTrue(self.scegli("a" * 45000))
        self.conn.close.assert_called_once()

    def test_strumenti(self):
        self.assertTrue(self.scegli("a" * 30000, tools=[{}], max_tokens=8000))
        self.conn.request.assert_not_called()

    def test_conteggio_invalido(self):
        self.r.read.return_value = b'{}'
        self.assertTrue(self.scegli("a" * 45000))


if __name__ == "__main__":
    unittest.main()
