"""Testes da janela principal (Tk) e das melhorias de robustez."""
import json
import os
import socket
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))

from fake_modem import FakeModem  # noqa: E402

import app as appmod  # noqa: E402
import modem as M  # noqa: E402
import netscan  # noqa: E402

FORM = ('<form action="x" method="post"><input name="ssid" value="Casa">'
        '<input name="wpakey" type="password" value="segredo123">'
        '<input type="checkbox" name="en" value="1" checked></form>')


class AppUiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patches = [
            mock.patch("settings_store.SETTINGS", Path(self.tmp.name) / "config.json"),
            mock.patch.object(appmod.messagebox, "showinfo"),
            mock.patch.object(appmod.messagebox, "showwarning"),
            mock.patch.object(appmod.messagebox, "showerror"),
            mock.patch.object(appmod.messagebox, "askyesno", return_value=True),
            mock.patch("backup_actions.backups_dir", return_value=Path(self.tmp.name)),
        ]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        try:
            self.app = appmod.App()
        except tk.TclError:
            self.skipTest("sem display")
        self.addCleanup(self._close)
        self.app.update()
        self.app.modem = M.make_modem("192.168.0.1", self.app.profiles[0])
        self.app.page = "wifi.asp"
        self.app.forms = M.parse_forms(FORM)
        self.app.render()

    def _close(self):
        try:
            for job in self.app.tk.call("after", "info"):  # evita "invalid command name" ao fechar
                self.app.after_cancel(job)
            self.app._on_close()
        except tk.TclError:
            pass

    def test_render_cria_variaveis(self):
        self.assertEqual(self.app.vars[(0, "ssid")].get(), "Casa")
        self.assertIs(self.app.vars[(0, "en")].get(), True)

    def test_diff_mostra_antes_e_depois_sem_senha(self):
        self.app.vars[(0, "ssid")].set("Nova")
        self.app.vars[(0, "wpakey")].set("outrasenha1")
        form = self.app.forms[0]
        txt = self.app._diff_text([(0, form, self.app._form_values(0, form))])
        self.assertIn("Casa → Nova", txt)
        self.assertNotIn("segredo123", txt)
        self.assertNotIn("outrasenha1", txt)

    def test_validacao_wifi(self):
        self.app.vars[(0, "wpakey")].set("curta")
        form = self.app.forms[0]
        msg = self.app._validate_wifi([(0, form, self.app._form_values(0, form))])
        self.assertIn("8 a 63", msg)

    def test_rerender_preserva_edicoes(self):
        self.app.vars[(0, "ssid")].set("Editado")
        self.app._rerender()
        self.assertEqual(self.app.vars[(0, "ssid")].get(), "Editado")

    def test_backup_e_restauracao(self):
        path = self.app.save_backup(0)
        self.assertTrue(path and path.exists())
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["valores_originais"]["wpakey"], "***")
        self.app.vars[(0, "ssid")].set("Outra")
        self.app.vars[(0, "en")].set(False)
        self.app.restore_backup(str(path))
        self.assertEqual(self.app.vars[(0, "ssid")].get(), "Casa")
        self.assertIs(self.app.vars[(0, "en")].get(), True)
        self.assertEqual(self.app.vars[(0, "wpakey")].get(), "segredo123")  # senha não restaurada

    def test_erros_de_login_tem_tipo(self):
        self.app._login_failed(M.LockedError("bloqueado", 120))
        self.assertGreater(self.app._lock_until, 0)
        self.app._login_failed(M.AuthError("senha"))
        self.assertEqual(self.app._failed_logins, 1)
        self.app._login_failed(M.NetworkError("sem rede"))  # não deve levantar


class ModemRobustezTest(unittest.TestCase):
    def test_login_erro_tipado_e_cache(self):
        fake = FakeModem()
        self.addCleanup(fake.close)
        from tests_helpers import make_fake_modem  # noqa: PLC0415
        m = make_fake_modem(fake)
        with self.assertRaises(M.AuthError):
            m.login("admin", "errada")
        m.login("admin", "segredo")
        before = len(fake.posts)
        a = m.get_cached("wifi.html")
        self.assertIs(m.get_cached("wifi.html"), a)  # veio do cache
        m.submit("wifi.html", M.parse_forms(a)[0], {"ssid": "X"})
        self.assertEqual(len(fake.posts), before + 1)
        self.assertEqual(m._page_cache, {})  # enviar limpa o cache

    def test_sem_rede_vira_network_error(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        m = M.Modem("127.0.0.1", timeout=1)
        m.base = f"http://127.0.0.1:{port}/"
        with self.assertRaises(M.NetworkError):
            m.get("x")


class SweepTest(unittest.TestCase):
    def test_varre_todos_e_respeita_stop(self):
        sent = []
        fake = mock.Mock()
        fake.sendto.side_effect = lambda data, addr: sent.append(addr)
        hosts = [f"10.0.0.{i}" for i in range(1, 6)]
        with mock.patch("netscan.socket.socket", return_value=fake):
            netscan._sweep(hosts, settle=0)
            self.assertEqual({a[0] for a in sent}, set(hosts))
            sent.clear()
            stop = threading.Event()
            stop.set()
            netscan._sweep(hosts, stop=stop, settle=0)
            self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
