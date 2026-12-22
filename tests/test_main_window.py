"""Janela principal: conectar/desconectar com um modem falso, bloqueio de login, atalhos e rodapé."""
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(__file__))

from fake_modem import FakeModem  # noqa: E402
from tests_helpers import make_fake_modem  # noqa: E402

import app as appmod  # noqa: E402
import credits  # noqa: E402
import modem as M  # noqa: E402
import oui  # noqa: E402
import settings_store  # noqa: E402


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.fake = FakeModem()
        self.addCleanup(self.fake.close)
        self.ask = mock.Mock(return_value=True)
        patches = [
            mock.patch.object(settings_store, "SETTINGS", tmp / "config.json"),
            mock.patch("backup_actions.backups_dir", return_value=tmp),
            mock.patch.object(appmod.messagebox, "showinfo"),
            mock.patch.object(appmod.messagebox, "showwarning"),
            mock.patch.object(appmod.messagebox, "showerror"),
            mock.patch.object(appmod.messagebox, "askyesno", self.ask),
            mock.patch.object(appmod, "make_modem", lambda host, prof: make_fake_modem(self.fake)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        try:
            self.app = appmod.App()
        except tk.TclError:
            self.skipTest("sem display")
        self.addCleanup(self._close)
        self.app.update()
        self.app.host.set("127.0.0.1")
        self.app.user.set("admin")

    def _close(self):
        try:
            for job in self.app.tk.call("after", "info"):
                self.app.after_cancel(job)
            self.app._on_close()
        except tk.TclError:
            pass

    def pump(self, cond, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            self.app.update()
            if cond():
                return True
            time.sleep(0.02)
        return False

    def connect(self, pwd):
        self.app.pwd.set(pwd)
        self.app.connect()



class MainWindowTest(_Base):
    # ---------- conectar / desconectar ----------
    def test_conectar_habilita_botoes_limpa_senha_e_lista_paginas(self):
        self.connect("segredo")
        self.assertTrue(self.pump(lambda: self.app.modem is not None))
        self.assertEqual(self.app.pwd.get(), "")                      # senha não fica na tela
        self.assertEqual(str(self.app.btn_conn.cget("state")), "disabled")
        for b in (self.app.btn_reload, self.app.btn_save, self.app.btn_out):
            self.assertEqual(str(b.cget("state")), "normal")
        self.assertIn("Wi-Fi", self.app.menu.get(0, "end"))
        self.assertTrue(self.pump(lambda: bool(self.app.forms)))       # página carregada e desenhada
        self.assertEqual(self.app.vars[(0, "ssid")].get(), "Casa")

    def test_desconectar_volta_ao_estado_inicial(self):
        self.connect("segredo")
        self.assertTrue(self.pump(lambda: self.app.modem is not None))
        self.app.disconnect()
        self.assertIsNone(self.app.modem)
        self.assertEqual(str(self.app.btn_conn.cget("state")), "normal")
        self.assertEqual(str(self.app.btn_save.cget("state")), "disabled")
        self.assertEqual(self.app.status.get(), "Desconectado.")

    def test_senha_errada_conta_tentativas_e_oferece_ajuda(self):
        self.ask.return_value = False   # não abre a ajuda
        self.connect("errada")
        self.assertTrue(self.pump(lambda: self.app._failed_logins == 1))
        self.assertIsNone(self.app.modem)
        self.assertEqual(str(self.app.btn_conn.cget("state")), "normal")
        self.assertIn("Senha recusada", self.app.status.get())

    def test_apos_tres_erros_pede_confirmacao_antes_de_tentar(self):
        self.app._failed_logins = 3
        self.ask.return_value = False       # usuário desiste
        self.connect("qualquer")
        self.app.update()
        self.assertIn("bloqueio", self.ask.call_args[0][0].lower())
        self.assertEqual(self.app.status.get(), "Desconectado.")   # nem tentou conectar

    def test_ip_invalido_nao_tenta_conectar(self):
        self.app.host.set("não é ip")
        self.connect("segredo")
        self.assertIsNone(self.app.modem)
        self.assertEqual(self.app.status.get(), "IP inválido.")

    # ---------- bloqueio de login com contagem regressiva ----------
    def test_login_bloqueado_mostra_contagem_e_libera_no_fim(self):
        self.app._login_failed(M.LockedError("bloqueado", 2))
        self.assertEqual(str(self.app.btn_conn.cget("state")), "disabled")
        self.assertRegex(self.app.status.get(), r"Tente de novo em 0:0[12]")
        self.assertTrue(self.pump(lambda: str(self.app.btn_conn.cget("state")) == "normal", timeout=6))
        self.assertIn("Já pode tentar", self.app.status.get())

    def test_conectar_durante_o_bloqueio_e_recusado(self):
        self.app._lock_until = time.time() + 60
        self.connect("segredo")
        self.assertIsNone(self.app.modem)
        appmod.messagebox.showwarning.assert_called()

    # ---------- atalhos e rodapé ----------
    def test_atalhos_so_agem_com_modem_conectado(self):
        with mock.patch.object(self.app, "save") as save:
            self.app.event_generate("<Control-s>")
            self.app.update()
            save.assert_not_called()
        self.connect("segredo")
        self.assertTrue(self.pump(lambda: self.app.modem is not None))
        self.assertTrue(self.pump(lambda: bool(self.app.forms)))
        self.assertTrue(self.app.bind("<Control-s>"))
        self.assertTrue(self.app.bind("<F5>"))

    def test_rodape_com_creditos_e_copiar_pix(self):
        labels = []

        def walk(w):
            for c in w.winfo_children():
                if isinstance(c, tk.Widget) and c.winfo_class() in ("TLabel", "Label"):
                    labels.append(str(c.cget("text")))
                walk(c)
        walk(self.app)
        self.assertIn(credits.footer_text(), labels)
        self.app.copy_pix()
        self.assertEqual(self.app.clipboard_get(), credits.PIX)


class FabricantesVelhosTest(unittest.TestCase):
    def test_idade_da_lista(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "oui.csv"
            with mock.patch.object(oui, "_data_file", return_value=f):
                self.assertIsNone(oui.data_age_days())
                self.assertTrue(oui.is_stale())
                self.assertIn("básica", oui.status_text())
                f.write_text("Registry,Assignment,Organization Name\n", encoding="utf-8")
                now = f.stat().st_mtime
                self.assertEqual(oui.data_age_days(now + 5 * 86400), 5)
                self.assertFalse(oui.is_stale(now + 5 * 86400))
                self.assertTrue(oui.is_stale(now + 120 * 86400))
                self.assertIn("120 dias", oui.status_text(now + 120 * 86400))


if __name__ == "__main__":
    unittest.main()


class SessaoExpiradaTest(_Base):

    def test_sessao_expirada_pede_a_senha_uma_so_vez_e_reconecta(self):
        self.connect("segredo")
        self.assertTrue(self.pump(lambda: self.app.modem is not None))
        self.assertTrue(self.pump(lambda: bool(self.app.forms)))
        self.fake.logged = False                 # o modem derruba a sessão
        asked = []
        with mock.patch.object(appmod.simpledialog, "askstring",
                               side_effect=lambda *a, **k: asked.append(a) or "segredo"):
            for _ in range(3):                   # vários erros seguidos (como no log real)
                self.app.run(lambda: (_ for _ in ()).throw(M.SessionExpired()), lambda r, e: None)
            self.assertTrue(self.pump(lambda: self.fake.logged))   # o login foi refeito
        self.assertEqual(len(asked), 1)
        self.assertTrue(self.fake.logged)
        self.assertIsNotNone(self.app.modem)

    def test_sessao_expirada_sem_senha_desconecta(self):
        self.connect("segredo")
        self.assertTrue(self.pump(lambda: self.app.modem is not None))
        with mock.patch.object(appmod.simpledialog, "askstring", return_value=""):
            self.app.run(lambda: (_ for _ in ()).throw(M.SessionExpired()), lambda r, e: None)
            self.assertTrue(self.pump(lambda: self.app.modem is None))
        self.assertEqual(self.app.status.get(), "Desconectado.")


class WatchActionsTest(_Base):
    """Alerta de aparelho novo e monitor de quedas (watch_actions.WatchMixin)."""

    def test_queda_e_volta_aparecem_no_status_e_no_historico(self):
        from datetime import datetime, timedelta
        start = datetime(2026, 1, 1, 12, 0)
        with mock.patch("watch_actions.log_event") as log, \
                mock.patch("watch_actions.device_alerts.notify") as notify:
            self.app._show_conn_event("down", {"start": start, "end": None})
            self.assertIn("fora do ar", self.app.status.get())
            self.app._show_conn_event("up", {"start": start, "end": start + timedelta(seconds=125)})
            self.assertIn("2 min 5 s", self.app.status.get())
        self.assertEqual([c.args[0] for c in log.call_args_list], ["Queda de internet", "Internet voltou"])
        self.assertEqual(notify.call_count, 2)

    def test_ligar_e_desligar_o_monitor_guarda_a_escolha(self):
        with mock.patch("conn_monitor.ConnectivityMonitor.start") as start:
            self.app._set_conn_monitor(True)
            start.assert_called_once()
            self.assertIsNotNone(self.app._conn_mon)
            self.assertTrue(self.app._conn_cfg()["enabled"])
            self.app._set_conn_monitor(False)
        self.assertIsNone(self.app._conn_mon)
        self.assertFalse(self.app._conn_cfg()["enabled"])

    def test_aparelho_novo_abre_o_aviso_e_ignorar_fecha(self):
        new = [{"mac": "AA:BB:CC:00:11:22", "ip": "10.0.0.9", "nome": "tv"}]
        with mock.patch("watch_actions.log_event"), \
                mock.patch("watch_actions.device_alerts.notify"), \
                mock.patch("watch_actions.device_alerts.alarm"), \
                mock.patch.object(settings_store, "SETTINGS", Path(self.tmp.name) / "c2.json"):
            self.app._show_new_devices(new)
            popup = self.app._new_devices_popup
            self.assertTrue(popup.winfo_exists())
            self.app._close_new_devices_popup()
        self.assertIsNone(self.app._new_devices_popup)


class DicaDeRedeTest(_Base):
    def test_timeout_com_modem_em_outra_rede_explica_o_wifi_errado(self):
        import ipaddress
        self.app.host.set("10.0.0.1")
        with mock.patch.object(appmod.netscan, "_local_network",
                               return_value=ipaddress.ip_network("192.168.100.0/24")), \
                mock.patch.object(appmod.netscan, "local_ip", return_value="192.168.100.12"):
            self.app._login_failed(M.NetworkError("Não foi possível falar com o modem: timed out"))
        text = appmod.messagebox.showerror.call_args[0][1]
        self.assertIn("fora dela", text)
        self.assertIn("192.168.100.0/24", text)

    def test_mesma_rede_mantem_a_mensagem_antiga(self):
        import ipaddress
        self.app.host.set("10.0.0.1")
        with mock.patch.object(appmod.netscan, "_local_network",
                               return_value=ipaddress.ip_network("10.0.0.0/24")), \
                mock.patch.object(appmod.netscan, "local_ip", return_value="10.0.0.5"):
            self.app._login_failed(M.NetworkError("timed out"))
        self.assertIn("Procurar modem", appmod.messagebox.showerror.call_args[0][1])


class MostrarSenhaTest(_Base):
    def test_marcar_mostra_e_desmarcar_esconde(self):
        self.assertEqual(str(self.app.pwd_entry.cget("show")), "*")
        self.app.show_pwd.set(True)
        self.app._toggle_pwd()
        self.assertEqual(str(self.app.pwd_entry.cget("show")), "")
        self.app.show_pwd.set(False)
        self.app._toggle_pwd()
        self.assertEqual(str(self.app.pwd_entry.cget("show")), "*")

    def test_conectar_volta_a_esconder_a_senha(self):
        self.app.show_pwd.set(True)
        self.app._toggle_pwd()
        self.connect("segredo")
        self.assertTrue(self.pump(lambda: self.app.modem is not None))
        self.assertEqual(str(self.app.pwd_entry.cget("show")), "*")
        self.assertFalse(self.app.show_pwd.get())
