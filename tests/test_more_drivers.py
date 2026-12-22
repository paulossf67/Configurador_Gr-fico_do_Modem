"""Testes dos drivers Multilaser, Mercusys e Intelbras ACtion.

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real nem de janela.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drivers import DRIVERS, fingerprint, get_driver  # noqa: E402
from modem import _match_profile, make_modem  # noqa: E402
from profiles import load_profiles  # noqa: E402


class TestMoreDriversRegistry(unittest.TestCase):
    def test_tres_novos_registrados(self):
        for nome in ("multilaser", "mercusys", "intelbras-action"):
            self.assertIn(nome, DRIVERS, f"driver {nome} não registrado")
            self.assertIsNotNone(get_driver(nome))

    def test_sem_alias_duplicado_do_action(self):
        # A descoberta deriva o nome da classe; DRIVER_NAME evita o
        # alias "intelbrasaction" ao lado de "intelbras-action".
        self.assertNotIn("intelbrasaction", DRIVERS)

    def test_fingerprint_novos(self):
        self.assertEqual(fingerprint("<html>Multilaser RE163</html>"), "multilaser")
        self.assertEqual(fingerprint("<html>Mercusys MW301R mwlogin.net</html>"), "mercusys")
        self.assertEqual(fingerprint("Mercusys MW305R"), "mercusys")
        self.assertEqual(fingerprint("<html>Intelbras ACtion RG 1200</html>"), "intelbras-action")
        self.assertEqual(fingerprint("<html>Intelbras ACtion RF 1200</html>"), "intelbras-action")

    def test_fingerprint_nao_confunde_gf1200_com_action(self):
        # A página do GF1200 tem "Intelbras" mas não tem "RG 1200":
        # continua sendo o driver da API, não o do painel HTML.
        self.assertEqual(fingerprint("<html>Intelbras GF1200</html>"), "intelbras")
        self.assertEqual(fingerprint("<html>Intelbras</html>"), "intelbras")


class TestMoreDriversPerfis(unittest.TestCase):
    def test_doze_perfis_tres_novos_experimentais(self):
        # Só os embutidos: load_profiles() sem argumento soma os 15
        # JSONs da pasta "perfis" (27 no total na 1.7.0). Passar uma
        # pasta vazia desliga os externos e devolve só os 12 embutidos.
        with tempfile.TemporaryDirectory() as d:
            perfis = load_profiles(folder=d)
        self.assertEqual(len(perfis), 12)
        novos = {p.id: p for p in perfis
                 if p.id in ("multilaser-re163", "mercusys-mw301r",
                             "intelbras-action-rg1200")}
        self.assertEqual(len(novos), 3)
        for p in novos.values():
            self.assertFalse(p.verified, f"{p.id} não pode nascer verificado")
        self.assertEqual(novos["multilaser-re163"].host, "192.168.0.1")
        self.assertEqual(novos["multilaser-re163"].driver, "multilaser")
        self.assertEqual(novos["mercusys-mw301r"].host, "192.168.1.1")
        self.assertEqual(novos["mercusys-mw301r"].driver, "mercusys")
        self.assertEqual(novos["intelbras-action-rg1200"].host, "10.0.0.1")
        self.assertEqual(novos["intelbras-action-rg1200"].driver, "intelbras-action")

    def test_action_antes_do_gf1200_na_lista(self):
        ids = [p.id for p in load_profiles()]
        self.assertLess(ids.index("intelbras-action-rg1200"),
                        ids.index("intelbras-gf1200"))

    def test_make_modem_escolhe_a_classe_certa(self):
        from drivers.intelbras_action import IntelbrasActionModem
        from drivers.mercusys import MercusysModem
        from drivers.multilaser import MultilaserModem
        for p in load_profiles():
            m = make_modem("192.168.0.1", p)
            self.assertEqual(m.profile.id, p.id)
        perfis = {p.id: p for p in load_profiles()}
        self.assertIsInstance(make_modem("192.168.0.1", perfis["multilaser-re163"]),
                              MultilaserModem)
        self.assertIsInstance(make_modem("192.168.1.1", perfis["mercusys-mw301r"]),
                              MercusysModem)
        self.assertIsInstance(make_modem("10.0.0.1", perfis["intelbras-action-rg1200"]),
                              IntelbrasActionModem)

    def test_match_profile_action_antes_do_gf1200(self):
        perfis = load_profiles()
        prof, how = _match_profile(
            "<html>Intelbras ACtion RG 1200</html>", {}, perfis)
        self.assertEqual(prof.id, "intelbras-action-rg1200")
        # O fingerprint vem antes da assinatura do perfil (ver modem.py):
        # o número do modelo desempata a favor do ACtion.
        self.assertEqual(how, "fingerprint")
        # E a página do GF1200 continua casando com o GF1200.
        prof, how = _match_profile("<html>Intelbras GF1200</html>", {}, perfis)
        self.assertEqual(prof.id, "intelbras-gf1200")

    def test_match_profile_rf1200_pelo_fingerprint(self):
        # O RF 1200 não casa pela assinatura do perfil ("RG 1200"), mas
        # o fingerprint com número de modelo desempata a favor do ACtion.
        perfis = load_profiles()
        prof, how = _match_profile(
            "<html>Intelbras ACtion RF 1200</html>", {}, perfis)
        self.assertEqual(prof.id, "intelbras-action-rg1200")
        self.assertEqual(how, "fingerprint")


if __name__ == "__main__":
    unittest.main()
