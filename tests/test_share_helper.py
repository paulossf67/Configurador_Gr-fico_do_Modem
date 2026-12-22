"""Testes do share_helper: leitura do `net view`, diagnóstico e janela (sem rede)."""
import ipaddress
import gc
import os
import subprocess
import sys
import time
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import share_helper as sh  # noqa: E402

NET_VIEW_PT = """Recursos compartilhados em \\\\192.168.0.5

Nome do compartilhamento  Tipo       Usado como  Comentário
-------------------------------------------------------------------------------
Documentos                Disco                  Meus arquivos
HP-Laser                  Impressão
C$                        Disco                  Recurso padrão
O comando foi concluído com êxito.
"""


class ParseTest(unittest.TestCase):
    def test_parse_net_view(self):
        self.assertEqual(sh.parse_net_view(NET_VIEW_PT),
                         [("Documentos", "disco"), ("HP-Laser", "impressora")])

    def test_parse_vazio(self):
        self.assertEqual(sh.parse_net_view("nada aqui"), [])

    def test_erro_conhecido(self):
        self.assertIn("Acesso negado", sh.explain_net_error("Erro de sistema 5."))
        self.assertIn("não encontrado", sh.explain_net_error("System error 53 has occurred."))
        self.assertIn("código 7", sh.explain_net_error("Erro de sistema 7.").replace("(", "").replace(")", ""))

    def test_unc(self):
        self.assertEqual(sh.unc("10.0.0.2"), "\\\\10.0.0.2")
        self.assertEqual(sh.unc("10.0.0.2", "Docs"), "\\\\10.0.0.2\\Docs")

    def test_kind(self):
        self.assertEqual(sh.shares_kind({445: True}), "pastas")
        self.assertEqual(sh.shares_kind({9100: True}), "impressora")
        self.assertEqual(sh.shares_kind({445: True, 631: True}), "ambos")
        self.assertEqual(sh.shares_kind({445: False}), "")


class ListSharesTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "só Windows")
    def test_ok_e_erro(self):
        ok = subprocess.CompletedProcess([], 0, NET_VIEW_PT.encode("cp850"), b"")
        shares, err = sh.list_shares("1.2.3.4", run=lambda *a, **k: ok)
        self.assertEqual((len(shares), err), (2, ""))
        bad = subprocess.CompletedProcess([], 2, b"", b"Erro de sistema 5.")
        shares, err = sh.list_shares("1.2.3.4", run=lambda *a, **k: bad)
        self.assertEqual(shares, [])
        self.assertIn("Acesso negado", err)


def _diag(**over):
    kw = dict(ping=lambda ip: True, probe_fn=lambda ip: {445: True, 139: True},
              local_net=ipaddress.ip_network("10.0.0.0/24"), profile_fn=lambda: "Private",
              shares_fn=lambda ip: ([("Docs", "disco")], ""), name_fn=lambda ip: "PC-SALA")
    kw.update(over)
    return sh.diagnose("10.0.0.7", **kw)


class DiagnoseTest(unittest.TestCase):
    def test_tudo_certo(self):
        checks = _diag()
        self.assertTrue(all(c.status in ("ok", "info") for c in checks))
        self.assertIn("Tudo certo", sh.summarize(checks))

    def test_porta_fechada(self):
        checks = _diag(probe_fn=lambda ip: {445: False})
        self.assertIn("Porta 445", sh.summarize(checks))
        self.assertNotIn("Listar pastas", [c.name for c in checks])

    def test_perfil_publico(self):
        checks = _diag(profile_fn=lambda: "Public")
        self.assertIn("Perfil de rede", sh.summarize(checks))

    def test_outra_subrede(self):
        checks = _diag(local_net=ipaddress.ip_network("192.168.1.0/24"))
        self.assertEqual(next(c for c in checks if c.name == "Mesma rede").status, "warn")

    def test_sem_ping_e_a_primeira_causa(self):
        self.assertIn("Aparelho responde", sh.summarize(_diag(ping=lambda ip: False)))

    def test_erro_ao_listar_vira_aviso(self):
        checks = _diag(shares_fn=lambda ip: ([], "Acesso negado"))
        self.assertEqual(next(c for c in checks if c.name == "Listar pastas").status, "warn")


class ReservationTest(unittest.TestCase):
    def test_texto(self):
        t = sh.reservation_text("10.0.0.7", "AA:BB:CC:00:00:07", "10.0.0.1")
        for s in ("10.0.0.7", "AA:BB:CC:00:00:07", "http://10.0.0.1/"):
            self.assertIn(s, t)


class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.addCleanup(gc.collect)  # coleta aqui, na thread principal: o Tk cai se uma thread coletar uma Variable

    def _pump(self, win, cond):
        end = time.time() + 5
        while time.time() < end and not cond():
            self.root.update()
            time.sleep(0.02)
        self.assertTrue(cond())

    def test_procurar_preenche_lista(self):
        with mock.patch.object(sh, "probe", return_value={445: True}), \
                mock.patch.object(sh, "list_shares", return_value=([("Docs", "disco")], "")):
            w = sh.ShareWindow(self.root, {"ip": "10.0.0.7", "mac": "AA"}, "10.0.0.1")
            w.find_shares()
            self._pump(w, lambda: w.shares_tree.get_children())
        self.assertEqual(w.shares_tree.item(w.shares_tree.get_children()[0], "values")[0], "Docs")
        w.shares_tree.selection_set(w.shares_tree.get_children()[0])
        with mock.patch.object(sh, "open_path") as op:
            w.open_selected()
        op.assert_called_once_with("\\\\10.0.0.7\\Docs")
        w.destroy()

    def test_diagnostico_mostra_resumo(self):
        w = sh.ShareWindow(self.root, {"ip": "10.0.0.7", "mac": "AA"}, "", ping=lambda ip: True)
        with mock.patch.object(sh, "probe", return_value={445: False}), \
                mock.patch.object(sh, "network_profile", return_value="Private"), \
                mock.patch.object(sh.devices, "netbios_name", return_value=""):
            w.run_diag()
            self._pump(w, lambda: "Provável causa" in w.diag_summary.cget("text"))
        w.destroy()


if __name__ == "__main__":
    unittest.main()
