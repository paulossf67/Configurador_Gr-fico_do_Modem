"""Testes do Modo Simples (lógica pura, sem janela real).

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real nem de display: os modems são simulados.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import simple_mode as sm  # noqa: E402
from modem import ModemError, parse_forms  # noqa: E402

WIFI_HTML = """
<html><form action="/wifi.asp" method="post">
<input type="hidden" name="session" value="abc">
<input type="text" name="ssid" value="MinhaRede">
<input type="password" name="psk" value="senha1234">
<input type="checkbox" name="broadcast" value="1" checked>
</form></html>
"""

LOGIN_HTML = """
<html><form action="/login" method="post">
<input type="text" name="username">
<input type="password" name="password">
</form></html>
"""


class FakeGeneric:
    """Modem genérico simulado: páginas + HTML fixo por página."""

    def __init__(self, pages, html_by_page):
        self.pages = pages
        self._html = html_by_page
        self.got = []
        self.submitted = []

    def get(self, page):
        self.got.append(page)
        return self._html[page]

    def submit(self, page, form, values):
        self.submitted.append((page, form, values))
        return "ok"


class FakeIntelbras:
    """Intelbras simulado: wifi()/set_wifi()/apply()/reboot()."""

    custom = True

    def __init__(self, nets):
        self._nets = [dict(n) for n in nets]
        self.set_calls = []
        self.applied = False
        self.rebooted = False

    def wifi(self):
        return [dict(n) for n in self._nets]

    def set_wifi(self, net, ssid=None, password=None, broadcast=None, enabled=None):
        self.set_calls.append((net, password))

    def apply(self):
        self.applied = True

    def reboot(self):
        self.rebooted = True


def wifi_modem(html=WIFI_HTML):
    return FakeGeneric({"Rede Wi-Fi": "wifi.asp", "Status": "status.asp"},
                       {"wifi.asp": html})


class TestFindWifiPage(unittest.TestCase):
    def test_acha_pelo_nome(self):
        self.assertEqual(
            sm.find_wifi_page({"Status": "s.asp", "Rede Wi-Fi": "wifi.asp"}),
            ("Rede Wi-Fi", "wifi.asp"))

    def test_nao_diferencia_maiusculas(self):
        self.assertEqual(
            sm.find_wifi_page({"WIRELESS Settings": "w.asp"}),
            ("WIRELESS Settings", "w.asp"))

    def test_sem_pagina_wifi(self):
        self.assertEqual(sm.find_wifi_page({"Status": "s.asp"}), (None, None))
        self.assertEqual(sm.find_wifi_page({}), (None, None))


class TestFindWifiFields(unittest.TestCase):
    def test_ssid_e_senha(self):
        form, ssid, pwd = sm.find_wifi_fields(parse_forms(WIFI_HTML))
        self.assertEqual(ssid.name, "ssid")
        self.assertEqual(pwd.name, "psk")
        self.assertEqual(ssid.value, "MinhaRede")
        self.assertEqual(pwd.value, "senha1234")

    def test_ssid_por_nome_e_senha_texto(self):
        html = ('<form action="/w" method="post">'
                '<input type="text" name="network_name" value="Casa">'
                '<input type="text" name="wpa_key" value="segredo99">'
                '</form>')
        _f, ssid, pwd = sm.find_wifi_fields(parse_forms(html))
        self.assertEqual(ssid.name, "network_name")
        self.assertEqual(pwd.name, "wpa_key")

    def test_rede_aberta_sem_senha(self):
        html = ('<form action="/w" method="post">'
                '<input type="text" name="ssid" value="Aberta">'
                '</form>')
        form, ssid, pwd = sm.find_wifi_fields(parse_forms(html))
        self.assertIsNotNone(form)
        self.assertEqual(ssid.name, "ssid")
        self.assertIsNone(pwd)

    def test_sem_ssid_nao_acha(self):
        self.assertEqual(sm.find_wifi_fields(parse_forms(LOGIN_HTML)),
                         (None, None, None))


class TestReadWifiGeneric(unittest.TestCase):
    def test_le_ssid_e_senha(self):
        wifi = sm.read_wifi(wifi_modem())
        self.assertEqual(wifi["kind"], "generic")
        self.assertEqual(wifi["ssid"], "MinhaRede")
        self.assertEqual(wifi["password"], "senha1234")

    def test_sem_pagina_wifi(self):
        m = FakeGeneric({"Status": "s.asp"}, {"s.asp": "<html></html>"})
        with self.assertRaises(sm.WifiNotFound) as ctx:
            sm.read_wifi(m)
        self.assertIn("Use o menu normal", str(ctx.exception))

    def test_sem_campos_wifi(self):
        m = wifi_modem('<html><form action="/w" method="post">'
                       '<input type="text" name="outro" value="x"></form></html>')
        with self.assertRaises(sm.WifiNotFound):
            sm.read_wifi(m)

    def test_pagina_de_login_e_sessao_expirada(self):
        m = wifi_modem(LOGIN_HTML)
        with self.assertRaises(ModemError) as ctx:
            sm.read_wifi(m)
        self.assertIn("Conecte-se novamente", str(ctx.exception))


class TestChangeGeneric(unittest.TestCase):
    def test_troca_senha_mantendo_os_outros_campos(self):
        m = wifi_modem()
        wifi = sm.read_wifi(m)
        with mock.patch.object(sm, "save_simple_backup", return_value=None):
            out = sm.change_wifi_password(m, wifi, "novaSenha99")
        self.assertEqual(out["password"], "novaSenha99")
        self.assertEqual(len(m.submitted), 1)
        page, _form, values = m.submitted[0]
        self.assertEqual(page, "wifi.asp")
        self.assertEqual(values["psk"], "novaSenha99")
        self.assertEqual(values["ssid"], "MinhaRede")  # não mudou
        self.assertEqual(values["session"], "abc")  # campo oculto preservado
        self.assertEqual(values["broadcast"], "1")  # checkbox marcado preservado

    def test_rede_aberta_nao_tem_como_trocar(self):
        html = ('<form action="/w" method="post">'
                '<input type="text" name="ssid" value="Aberta"></form>')
        m = wifi_modem(html)
        wifi = sm.read_wifi(m)
        self.assertEqual(wifi["password"], "")
        with self.assertRaises(sm.WifiNotFound):
            sm.change_wifi_password(m, wifi, "novaSenha99")


class TestIntelbras(unittest.TestCase):
    def test_le_primeira_rede(self):
        nets = [{"id": 1, "ssid": "Casa", "key_plain": "abc12345", "banda": "2,4 GHz"},
                {"id": 2, "ssid": "Casa_5G", "key_plain": "abc12345", "banda": "5 GHz"}]
        wifi = sm.read_wifi(FakeIntelbras(nets))
        self.assertEqual(wifi["kind"], "intelbras")
        self.assertEqual(wifi["ssid"], "Casa")
        self.assertEqual(wifi["password"], "abc12345")
        self.assertEqual(wifi["banda"], "2,4 GHz")

    def test_sem_redes(self):
        with self.assertRaises(sm.WifiNotFound):
            sm.read_wifi(FakeIntelbras([]))

    def test_troca_senha_e_aplica(self):
        nets = [{"id": 1, "ssid": "Casa", "key_plain": "abc12345", "banda": "2,4 GHz"}]
        m = FakeIntelbras(nets)
        wifi = sm.read_wifi(m)
        with mock.patch.object(sm, "save_simple_backup_intelbras", return_value=None):
            out = sm.change_wifi_password(m, wifi, "novaSenha99")
        self.assertEqual(out["password"], "novaSenha99")
        self.assertEqual(m.set_calls, [(nets[0], "novaSenha99")])
        self.assertTrue(m.applied)


class TestReboot(unittest.TestCase):
    def test_com_metodo_reboot(self):
        m = FakeIntelbras([{"id": 1, "ssid": "Casa", "key_plain": "x"}])
        self.assertTrue(sm.reboot_modem(m))
        self.assertTrue(m.rebooted)

    def test_pela_pagina_reiniciar(self):
        m = FakeGeneric({"Reiniciar": "reboot.asp", "Status": "s.asp"},
                        {"reboot.asp": "ok", "s.asp": ""})
        self.assertTrue(sm.reboot_modem(m))
        self.assertEqual(m.got, ["reboot.asp"])

    def test_sem_reinicio(self):
        m = FakeGeneric({"Status": "s.asp"}, {"s.asp": ""})
        with self.assertRaises(sm.RebootNotSupported):
            sm.reboot_modem(m)


class TestBackup(unittest.TestCase):
    def test_backup_generico_mascara_senha(self):
        import tempfile
        m = wifi_modem()
        wifi = sm.read_wifi(m)
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(sm, "_backups_dir", return_value=Path(d)):
                path = sm.save_simple_backup(m, wifi["page"], wifi["form"])
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual(data["pagina"], "wifi.asp")
        self.assertEqual(data["valores_originais"]["psk"], "***")
        self.assertEqual(data["valores_originais"]["ssid"], "MinhaRede")


if __name__ == "__main__":
    unittest.main()
