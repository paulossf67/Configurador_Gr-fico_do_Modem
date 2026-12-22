"""Testes da janela de aparelhos (NetworkWindow), sem rede e sem tocar nos seus dados."""
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import devices  # noqa: E402
import netscan  # noqa: E402
import settings_store  # noqa: E402

GW = "10.0.0.1"
BASE = [("10.0.0.1", "D8:77:8B:C1:3B:57", "modem"),
        ("10.0.0.10", "AA:BB:CC:00:00:10", "tv-sala"),
        ("10.0.0.2", "AA:BB:CC:00:00:02", "celular")]


class NetworkWindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.rows = list(BASE)
        patches = [
            mock.patch.object(devices, "_store_path", return_value=tmp / "devices.json"),
            mock.patch.object(settings_store, "SETTINGS", tmp / "config.json"),
            mock.patch.object(netscan, "scan", side_effect=lambda *a, **k: list(self.rows)),
            mock.patch.object(devices, "scan_ports", return_value=[]),
            mock.patch.object(devices, "netbios_name", return_value=""),
            mock.patch.object(netscan.messagebox, "showinfo"),
            mock.patch.object(netscan.messagebox, "showwarning"),
            mock.patch.object(netscan.messagebox, "showerror"),
            mock.patch.object(netscan.messagebox, "askyesno", return_value=True),
            mock.patch.object(netscan.NetworkWindow, "bell"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        self.root.withdraw()
        self.addCleanup(self._cleanup)
        self.win = netscan.NetworkWindow(self.root, GW)
        self.wait_scan()

    def _cleanup(self):
        try:
            self.win._stop.set()
            for job in self.root.tk.call("after", "info"):
                self.root.after_cancel(job)
            self.root.destroy()
        except tk.TclError:
            pass

    def wait_scan(self, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            self.root.update()
            if not self.win._running and self.win.rows:
                return
            time.sleep(0.02)
        self.fail("a varredura não terminou")

    def rescan(self):
        self.win.start()
        self.wait_scan()

    def ips(self):
        return [self.win.tree.item(i, "values")[0] for i in self.win.tree.get_children()]

    def select(self, ip):
        for i in self.win.tree.get_children():
            if self.win.tree.item(i, "values")[0] == ip:
                self.win.tree.selection_set(i)
                self.root.update()
                return
        self.fail(f"{ip} não está na lista")

    # ---------- lista, ordem e filtro ----------
    def test_lista_os_aparelhos_e_marca_o_modem(self):
        self.assertEqual(sorted(self.ips()), ["10.0.0.1", "10.0.0.10", "10.0.0.2"])
        nomes = {self.win.tree.item(i, "values")[0]: self.win.tree.item(i, "values")[2]
                 for i in self.win.tree.get_children()}
        self.assertIn("(modem/roteador)", nomes[GW])
        self.assertIn("3 aparelho(s)", self.win.info.cget("text"))

    def test_ordenacao_por_ip_e_numerica_e_inverte(self):
        self.assertEqual(self.ips(), ["10.0.0.1", "10.0.0.2", "10.0.0.10"])  # não 1, 10, 2
        self.win._sort_by("ip")
        self.assertEqual(self.ips(), ["10.0.0.10", "10.0.0.2", "10.0.0.1"])

    def test_filtro_por_texto(self):
        self.win.filter.set("tv-sala")
        self.assertEqual(self.ips(), ["10.0.0.10"])
        self.win.filter.set("")
        self.assertEqual(len(self.ips()), 3)

    # ---------- novos aparelhos, confiança e alerta ----------
    def test_primeira_varredura_nao_alarma_e_segunda_avisa_do_novo(self):
        self.assertFalse(self.win.alert.winfo_ismapped())
        self.assertFalse(any(r["new"] for r in self.win.rows))
        self.rows.append(("10.0.0.50", "AA:BB:CC:00:00:50", "intruso"))
        self.rescan()
        novos = [r for r in self.win.rows if r["new"]]
        self.assertEqual([r["ip"] for r in novos], ["10.0.0.50"])
        self.assertEqual(novos[0]["situacao"], "NOVO")
        self.assertIn("1 aparelho(s) novo(s)", self.win.alert.cget("text"))
        self.win.bell.assert_called()

    def test_marcar_como_meu_tira_o_novo_e_persiste(self):
        self.rows.append(("10.0.0.50", "AA:BB:CC:00:00:50", "visita"))
        self.rescan()
        self.select("10.0.0.50")
        self.win.toggle_trusted()
        row = next(r for r in self.win.rows if r["ip"] == "10.0.0.50")
        self.assertEqual(row["situacao"], "Meu ✔")
        self.assertTrue(devices.is_trusted(devices.load_history(), "AA:BB:CC:00:00:50"))
        self.win.only_untrusted.set(True)
        self.assertNotIn("10.0.0.50", self.ips())

    def test_todos_sao_meus(self):
        self.rows.append(("10.0.0.50", "AA:BB:CC:00:00:50", "visita"))
        self.rescan()
        self.win.trust_all()
        self.assertTrue(all(r["situacao"] == "Meu ✔" for r in self.win.rows
                            if netscan._MAC_RE.match(r["mac"])))
        self.assertFalse(self.win.alert.winfo_ismapped())

    def test_apelido_e_gravado(self):
        self.select("10.0.0.10")
        with mock.patch.object(netscan.simpledialog, "askstring", return_value="TV da sala"):
            self.win.edit_nickname()
        self.assertEqual(devices.load_history()["AA:BB:CC:00:00:10"]["apelido"], "TV da sala")
        self.win.filter.set("TV da sala")
        self.assertEqual(self.ips(), ["10.0.0.10"])

    # ---------- copiar e exportar ----------
    def test_copiar_ip_e_mac(self):
        self.select("10.0.0.2")
        self.win.copy("ip")
        self.assertEqual(self.root.clipboard_get(), "10.0.0.2")
        self.win.copy("mac")
        self.assertEqual(self.root.clipboard_get(), "AA:BB:CC:00:00:02")

    def test_exportar_csv_e_html(self):
        for kind in ("csv", "html"):
            out = Path(self.tmp.name) / f"saida.{kind}"
            with mock.patch.object(netscan.filedialog, "asksaveasfilename", return_value=str(out)):
                self.win.export(kind)
            text = out.read_text(encoding="utf-8-sig")
            self.assertIn("10.0.0.10", text)
            self.assertIn("AA:BB:CC:00:00:02", text)

    def test_exportar_cancelado_nao_cria_arquivo(self):
        with mock.patch.object(netscan.filedialog, "asksaveasfilename", return_value=""):
            self.win.export("csv")  # não deve levantar

    # ---------- bloquear / desbloquear ----------
    def test_nao_deixa_bloquear_o_proprio_modem(self):
        self.win.modem = mock.Mock()
        self.select(GW)
        self.win._block_action(True)
        self.win.modem.block_device.assert_not_called()
        netscan.messagebox.showwarning.assert_called()

    def test_bloquear_chama_o_modem_e_registra_o_evento(self):
        modem = mock.Mock()
        events = []
        self.win.modem = modem
        self.win._on_event = lambda a, d: events.append((a, d))
        self.select("10.0.0.10")
        self.win._block_action(True)
        end = time.time() + 5
        while self.win._block_running and time.time() < end:
            self.root.update()
            time.sleep(0.02)
        modem.block_device.assert_called_once_with("AA:BB:CC:00:00:10")
        self.assertEqual(events, [("Bloquear aparelho", "AA:BB:CC:00:00:10")])

    def test_bloquear_desabilitado_sem_modem_conectado(self):
        self.select("10.0.0.10")
        self.assertEqual(str(self.win.btn_block.cget("state")), "disabled")


if __name__ == "__main__":
    unittest.main()
