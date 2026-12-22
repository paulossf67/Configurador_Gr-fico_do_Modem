"""Testes da procura automática do modem (v1.4.0).

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real nem de janela: o Modem é simulado.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import modem  # noqa: E402
from profiles import GENERIC, load_profiles  # noqa: E402


class FakeModem:
    """Modem simulado: responde conforme o mapa host -> página inicial."""

    PAGES = {}

    def __init__(self, host, timeout=3):
        self.host = host
        self.last_headers = {}

    def identify(self):
        page = self.PAGES.get(self.host)
        if page is None:
            raise modem.ModemError("sem resposta")
        return page


class TestFindModems(unittest.TestCase):
    def setUp(self):
        self.profiles = load_profiles()
        FakeModem.PAGES = {
            # A assinatura do Vivo é "te_acceso_router" (o script de login).
            "192.168.15.1": "<html><script src='te_acceso_router.cgi'></script></html>",
            "192.168.0.1": "<html>TP-LINK Archer C6</html>",
            "192.168.100.1": "<html>Huawei EchoLife HG8245</html>",
            "192.168.1.1": "<html>pagina qualquer de um roteador</html>",
            "10.0.0.1": None,  # não responde
        }

    def test_acha_todos_e_ordena_identificados_primeiro(self):
        hosts = ["192.168.1.1", "192.168.15.1", "192.168.0.1",
                 "192.168.100.1", "10.0.0.1"]
        with mock.patch.object(modem, "Modem", FakeModem):
            found = modem.find_modems(self.profiles, hosts=hosts)
        # Os 3 identificados primeiro (na ordem dos candidatos), depois
        # o que só respondeu; o que não responde fica de fora.
        self.assertEqual([f["host"] for f in found],
                         ["192.168.15.1", "192.168.0.1", "192.168.100.1",
                          "192.168.1.1"])
        self.assertEqual(found[0]["profile"].id, "vivo-askey-rtf8225vw")
        self.assertEqual(found[0]["how"], "assinatura")
        self.assertEqual(found[1]["profile"].id, "tplink-archer")
        self.assertEqual(found[3]["profile"], GENERIC)
        self.assertEqual(found[3]["how"], "respondeu")

    def test_nenhum_responde(self):
        FakeModem.PAGES = {"192.168.0.1": None}
        with mock.patch.object(modem, "Modem", FakeModem):
            self.assertEqual(modem.find_modems(self.profiles, hosts=["192.168.0.1"]), [])

    def test_progress_e_stop(self):
        seen = []
        stop = __import__("threading").Event()
        with mock.patch.object(modem, "Modem", FakeModem):
            modem.find_modems(self.profiles, hosts=["192.168.15.1", "192.168.0.1"],
                              progress=lambda i, n: seen.append((i, n)))
        self.assertEqual(seen, [(1, 2), (2, 2)])
        stop.set()
        with mock.patch.object(modem, "Modem", FakeModem):
            self.assertEqual(
                modem.find_modems(self.profiles, hosts=["192.168.15.1"],
                                  stop=stop), [])

    def test_detect_continua_devolvendo_o_primeiro(self):
        hosts = ["192.168.1.1", "192.168.15.1"]
        with mock.patch.object(modem, "Modem", FakeModem):
            host, prof = modem.detect(self.profiles, hosts=hosts)
        # O Vivo identificado ganha do que só respondeu, mesmo vindo depois.
        self.assertEqual(host, "192.168.15.1")
        self.assertEqual(prof.id, "vivo-askey-rtf8225vw")

    def test_candidate_hosts_sem_duplicata_e_gateway_primeiro(self):
        with mock.patch("netscan.local_ip", return_value="192.168.0.42"):
            hosts = modem.candidate_hosts()
        self.assertEqual(hosts[0], "192.168.0.1")  # gateway da rede atual
        self.assertEqual(len(hosts), len(set(hosts)))
        for h in ("192.168.15.1", "10.0.0.1", "192.168.1.1", "192.168.100.1"):
            self.assertIn(h, hosts)


if __name__ == "__main__":
    unittest.main()
