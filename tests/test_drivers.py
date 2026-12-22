"""Testes da base de drivers (v1.3.0).

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real nem de janela.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drivers import DRIVERS, fingerprint, get_driver  # noqa: E402
from modem import ModemError, make_modem  # noqa: E402
from profiles import GENERIC, load_profiles  # noqa: E402


class TestRegistry(unittest.TestCase):
    def test_todos_os_drivers_registrados(self):
        for nome in ("generic", "intelbras", "tplink", "dlink",
                     "technicolor", "huawei", "zte", "nokia"):
            self.assertIn(nome, DRIVERS, f"driver {nome} não registrado")

    def test_driver_desconhecido(self):
        self.assertIsNone(get_driver("inexistente"))

    def test_fingerprint(self):
        self.assertEqual(fingerprint("<html>Huawei EchoLife HG8245</html>"), "huawei")
        self.assertEqual(fingerprint("TP-LINK Archer C6"), "tplink")
        self.assertEqual(fingerprint("ZTE ZXHN F660"), "zte")
        self.assertEqual(fingerprint("D-Link DIR-841"), "dlink")
        self.assertEqual(fingerprint("Technicolor TC7210"), "technicolor")
        self.assertEqual(fingerprint("Nokia G-140W"), "nokia")
        self.assertEqual(fingerprint("Intelbras GF1200"), "intelbras")
        self.assertIsNone(fingerprint("<html>pagina qualquer</html>"))

    def test_fingerprint_por_cabecalho(self):
        self.assertEqual(
            fingerprint("", {"Server": "Huawei Home Gateway"}), "huawei")


class TestPerfisEDispatch(unittest.TestCase):
    def test_doze_perfis_onze_experimentais(self):
        # Só os embutidos: load_profiles() sem argumento soma os 15
        # JSONs da pasta "perfis" (27 no total na 1.7.0). Passar uma
        # pasta vazia desliga os externos e devolve só os 12 embutidos.
        with tempfile.TemporaryDirectory() as d:
            perfis = load_profiles(folder=d)
        self.assertEqual(len(perfis), 12)
        experimentais = [p for p in perfis if not p.verified]
        self.assertEqual(len(experimentais), 11)  # só o Vivo é verificado

    def test_perfis_json_somam_quinze(self):
        # Os 15 arquivos .json da pasta "perfis" entram além dos 12
        # embutidos; nenhum deles pode quebrar a contagem dos embutidos.
        with tempfile.TemporaryDirectory() as d:
            embutidos = load_profiles(folder=d)
        self.assertEqual(len(load_profiles()) - len(embutidos), 15)

    def test_make_modem_escolhe_a_classe_certa(self):
        for p in load_profiles():
            m = make_modem("192.168.0.1", p)
            self.assertEqual(m.profile.id, p.id)
        from drivers.tplink import TplinkModem
        from drivers.huawei import HuaweiModem
        from intelbras import IntelbrasModem
        tplink = next(p for p in load_profiles() if p.id == "tplink-archer")
        self.assertIsInstance(make_modem("192.168.0.1", tplink), TplinkModem)
        huawei = next(p for p in load_profiles() if p.id == "huawei-echolife")
        self.assertIsInstance(make_modem("192.168.0.1", huawei), HuaweiModem)
        intel = next(p for p in load_profiles() if p.id == "intelbras-gf1200")
        self.assertIsInstance(make_modem("192.168.0.1", intel), IntelbrasModem)

    def test_driver_invalido_no_json_e_ignorado(self):
        import profiles
        with tempfile.TemporaryDirectory() as d:
            Path(d, "ruim.json").write_text(json.dumps(
                {"id": "ruim", "name": "Ruim", "driver": "inexistente"}),
                encoding="utf-8")
            Path(d, "esquema.json").write_text(json.dumps(
                {"id": "esq", "name": "Esq", "scheme": "ftp"}),
                encoding="utf-8")
            lista = load_profiles(folder=d)
        ids = [p.id for p in lista]
        self.assertNotIn("ruim", ids)
        self.assertNotIn("esq", ids)
        self.assertTrue(any("ruim" in p for p, _ in profiles.INVALID_PROFILES))


class TestTpLinkNovo(unittest.TestCase):
    def test_interface_nova_sem_biblioteca_avisa_como_instalar(self):
        # A interface nova agora delega ao driver novo; sem a biblioteca
        # instalada, o erro diz como instalar (nunca falha em silêncio
        # nem tenta falar com o modem de verdade — por isso o mock de
        # sys.modules, para o teste não depender da rede).
        import sys

        from drivers.tplink import TplinkModem
        m = TplinkModem("192.168.0.1")
        # Página inicial da interface nova: sem formulário de login.
        m.get = lambda page: "<html>tplinkwifi /cgi/login</html>"
        with mock.patch.dict(sys.modules, {"tplinkrouterc6u": None}):
            with self.assertRaises(ModemError) as ctx:
                m.login("admin", "senha")
        self.assertIn("pip install tplinkrouterc6u", str(ctx.exception))

    def test_interface_antiga_delega_ao_generico(self):
        from drivers.tplink import TplinkModem
        m = TplinkModem("192.168.0.1")
        form = ('<form action="/login" method="post">'
                '<input name="username"><input type="password" name="password">'
                '</form>')
        # login() chama get() 3 vezes: detecção do TP-Link, página inicial
        # do login genérico e conferência depois do POST. Nas 2 primeiras
        # vem o formulário; na última, a página já logada (sem senha).
        m.get = mock.Mock(side_effect=[form, form, "<html>logado</html>"])
        with mock.patch.object(TplinkModem, "_open", return_value="<html>ok</html>"):
            self.assertTrue(m.login("admin", "senha"))


if __name__ == "__main__":
    unittest.main()
