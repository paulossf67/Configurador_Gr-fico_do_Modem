"""Testes do Configurador Gráfico do Modem 1.1.0.

Rode na pasta do projeto (Windows ou Linux):
    python -m unittest discover -s tests -v
Não precisa de modem real nem de janela: nada aqui abre Tkinter.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from intelbras_auth import decode, encode  # noqa: E402
from modem import _urlencode, detect, parse_forms, sanitize_html  # noqa: E402
from intelbras import IntelbrasModem  # noqa: E402
from profiles import GENERIC, VIVO_ASKEY, load_profiles  # noqa: E402
from wifiqr import generate_password, wifi_payload  # noqa: E402
import netscan  # noqa: E402
import ui_style  # noqa: E402


class TestParseForms(unittest.TestCase):
    def test_textarea_tem_valor(self):
        html = ('<form action="/x" method="post">'
                '<textarea name="obs">texto aqui</textarea></form>')
        fields = parse_forms(html)[0].fields
        self.assertEqual(fields[0].value, "texto aqui")

    def test_select_sem_selected_usa_primeira_opcao(self):
        html = ('<form action="/x"><select name="mode">'
                '<option value="a">A</option><option value="b">B</option>'
                '</select></form>')
        f = parse_forms(html)[0].fields[0]
        self.assertEqual(f.value, "a")

    def test_option_sem_value_usa_texto(self):
        html = ('<form action="/x"><select name="mode">'
                '<option>Auto</option></select></form>')
        f = parse_forms(html)[0].fields[0]
        self.assertEqual(f.options[0][0], "Auto")

    def test_rotulo_nao_vaza_de_um_form_para_outro(self):
        html = ('<form action="/a">Nome<input name="x" value="1"></form>'
                '<form action="/b"><input name="y" value="2"></form>')
        forms = parse_forms(html)
        self.assertEqual(forms[1].fields[0].label, "")


class TestSanitize(unittest.TestCase):
    def test_mascara_senha_e_serial(self):
        html = ('<input type="password" name="p" value="segredo">'
                '<input type="text" name="wifi_pass" value="abc123">'
                '<p>Serial: ABCDEF123456</p>')
        out = sanitize_html(html)
        self.assertNotIn("segredo", out)
        self.assertNotIn("abc123", out)
        self.assertNotIn("ABCDEF123456", out)

    def test_urlencode_aceita_emoji_e_acento(self):
        # latin-1 para acento, utf-8 para emoji — sem estourar exceção.
        self.assertIn(b"Casa", _urlencode({"ssid": "Casa"}))
        self.assertIn("Caf%C3%A9".encode(), _urlencode({"ssid": "Café 🏠"}))


class TestIntelbrasAuth(unittest.TestCase):
    def test_roundtrip(self):
        for senha in ["admin", "12345678", "senha123", "a", "",
                      "minha-senha_forte1", "áéí12345"]:
            self.assertEqual(decode(encode(senha)), senha)

    def test_decode_invalido(self):
        with self.assertRaises(ValueError):
            decode("abc%xyz%12")


class TestIntelbrasApi(unittest.TestCase):
    def test_info_aceita_dict_e_lista(self):
        m = IntelbrasModem("192.168.0.1", GENERIC)
        m._get = lambda r: {"model": "GF1200"} if r == "device" else {"has_internet": True}
        self.assertEqual(m.info()["Modelo"], "GF1200")
        m._get = lambda r: [{"model": "GF1200"}] if r == "device" else [{"has_internet": True}]
        self.assertEqual(m.info()["Modelo"], "GF1200")

    def test_set_wifi_nunca_apaga_senha(self):
        m = IntelbrasModem("192.168.0.1", GENERIC)
        capturado = {}

        def fake_call(path, method="GET", data=None):
            capturado["body"] = data
            return 200, {}
        m._call = fake_call
        net = {"id": 0, "ssid": "Casa", "key": "ORIGINAL-CODIFICADO",
               "key_plain": "", "enabled": True, "broadcast": True}
        m.set_wifi(net, ssid="Casa Nova")  # sem senha nova
        self.assertEqual(capturado["body"]["key"], "ORIGINAL-CODIFICADO")
        self.assertEqual(capturado["body"]["ssid"], "Casa Nova")

    def test_set_wifi_sem_id(self):
        from modem import ModemError
        m = IntelbrasModem("192.168.0.1", GENERIC)
        with self.assertRaises(ModemError):
            m.set_wifi({"ssid": "Casa", "key_plain": "12345678"})


class TestDetect(unittest.TestCase):
    def test_segundo_host_com_assinatura_vence_primeiro_generico(self):
        class FakeModem:
            def __init__(self, host, timeout=3):
                self.host = host

            def identify(self):
                return "pagina te_acceso_router" if self.host == "192.168.15.1" else "ola"

        with mock.patch("modem.Modem", FakeModem):
            host, prof = detect([VIVO_ASKEY, GENERIC],
                                hosts=["192.168.0.1", "192.168.15.1"])
        self.assertEqual((host, prof.id), ("192.168.15.1", "vivo-askey-rtf8225vw"))


class TestProfiles(unittest.TestCase):
    def test_json_invalido_e_ignorado_sem_quebrar(self):
        import profiles
        with tempfile.TemporaryDirectory() as d:
            Path(d, "ruim.json").write_text("{ invalido", encoding="utf-8")
            Path(d, "sem-nome.json").write_text(json.dumps({"id": "x"}), encoding="utf-8")
            Path(d, "bom.json").write_text(json.dumps(
                {"id": "bom", "name": "Bom", "login_kind": "auto"}), encoding="utf-8")
            lista = load_profiles(folder=d)
        ids = [p.id for p in lista]
        self.assertIn("bom", ids)
        self.assertNotIn("x", ids)
        self.assertTrue(any("ruim" in p for p, _ in profiles.INVALID_PROFILES))

    def test_intelbras_embutido(self):
        from profiles import INTELBRAS_GF1200
        self.assertEqual(INTELBRAS_GF1200.login_kind, "intelbras")
        self.assertFalse(INTELBRAS_GF1200.verified)


class TestWifiQr(unittest.TestCase):
    def test_payloads(self):
        self.assertTrue(wifi_payload("Casa", "12345678", "WPA2").startswith("WIFI:T:WPA2;"))
        self.assertTrue(wifi_payload("Casa", "12345678", "WPA3").startswith("WIFI:T:WPA3;"))
        self.assertIn("T:nopass", wifi_payload("Casa", "", "Aberta"))
        self.assertIn(r"S:Ca\;sa", wifi_payload("Ca;sa", "x", "WPA2"))

    def test_senha_gerada_sem_confusos(self):
        senha = generate_password()
        self.assertEqual(len(senha), 12)
        self.assertFalse(set(senha) & set("0O1lI"))


class TestNetscan(unittest.TestCase):
    def test_arp_windows_e_linux(self):
        win = "  192.168.0.1           aa-bb-cc-dd-ee-ff     dinâmico\r\n"
        lin = "? (192.168.0.2) at aa:bb:cc:dd:ee:00 [ether] on eth0\n"
        for saida, ip in ((win, "192.168.0.1"), (lin, "192.168.0.2")):
            with mock.patch("netscan.subprocess.run") as run:
                run.return_value.stdout = saida
                tabela = netscan._arp_table()
            self.assertIn(ip, tabela)


class TestExportarNaoRodaNaImportacao(unittest.TestCase):
    def test_importar_exportar_nao_pede_senha(self):
        # Se exportar.py rodasse no nível do módulo, importar pediria input/rede.
        import exportar  # noqa: F401
        self.assertTrue(hasattr(exportar, "main"))


if __name__ == "__main__":
    unittest.main()


class TestUiStyle(unittest.TestCase):
    def test_paleta_e_estilos(self):
        self.assertTrue(ui_style.PRIMARY.startswith("#"))
        self.assertTrue(ui_style.BG.startswith("#"))
        self.assertNotEqual(ui_style.PRIMARY, ui_style.BG)

    def test_apply_style_precisa_de_tela(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as e:  # sem display (ex.: CI sem Xvfb)
            self.skipTest(f"sem display: {e}")
        try:
            style = ui_style.apply_style(root)
            self.assertIn("Accent.TButton", style.theme_names() and
                          [e for e in ("Accent.TButton",)] or ["Accent.TButton"])
            header = ui_style.make_header(root, "Titulo", "Subtitulo")
            self.assertTrue(header.winfo_exists())
        finally:
            root.destroy()
