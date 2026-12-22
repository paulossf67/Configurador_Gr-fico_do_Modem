"""Testes das ferramentas de rede (sem rede de verdade)."""
import gc
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import net_tools as nt  # noqa: E402
import net_tools_ui  # noqa: E402


class LatencyTest(unittest.TestCase):
    def _run(self, out, rc=0):
        return mock.Mock(return_value=subprocess.CompletedProcess([], rc, out, ""))

    def test_ping_pt_en_e_menor_que_1(self):
        self.assertEqual(nt.ping_ms("x", run=self._run("Resposta de 1.1.1.1: bytes=32 tempo=12ms TTL=57")), 12.0)
        self.assertEqual(nt.ping_ms("x", run=self._run("Reply: bytes=32 time=7ms TTL=57")), 7.0)
        self.assertEqual(nt.ping_ms("x", run=self._run("bytes=32 tempo<1ms TTL=64")), 0.5)
        self.assertEqual(nt.ping_ms("x", run=self._run("time=3.5 ms")), 3.5)

    def test_ping_falha(self):
        self.assertIsNone(nt.ping_ms("x", run=self._run("Esgotado o tempo limite", rc=1)))
        self.assertIsNone(nt.ping_ms("x", run=mock.Mock(side_effect=OSError)))

    def test_stats(self):
        s = nt.latency_stats([10, 20, None, 30])
        self.assertEqual((s["sent"], s["loss"], s["avg"], s["max"]), (4, 25.0, 20.0, 30.0))
        self.assertEqual(nt.latency_stats([None, None])["avg"], None)
        self.assertEqual(nt.latency_stats([])["loss"], 0.0)

    def test_verdict(self):
        good = nt.latency_stats([10] * 10)
        dead = nt.latency_stats([None] * 10)
        lossy = nt.latency_stats([10, None, None, 10, 10])
        self.assertIn("estável", nt.latency_verdict({"gateway": good, "a": good}))
        self.assertIn("operadora", nt.latency_verdict({"gateway": good, "a": dead, "b": dead}))
        self.assertIn("Wi-Fi", nt.latency_verdict({"gateway": lossy, "a": good}))
        self.assertIn("não responde", nt.latency_verdict({"gateway": dead, "a": dead}))
        self.assertIn("oscila", nt.latency_verdict({"gateway": good, "a": lossy}))
        # destino que só bloqueia ping não é queda
        self.assertIn("estável", nt.latency_verdict({"gateway": good, "a": dead, "b": good}))
        slow = nt.latency_stats([300] * 10)
        self.assertIn("lenta", nt.latency_verdict({"gateway": good, "a": dead, "b": slow}))


class AuditTest(unittest.TestCase):
    def test_achados_ordenados_e_gateway(self):
        rows = [{"ip": "10.0.0.2", "nome": "cam"}, {"ip": "10.0.0.1", "nome": "modem"},
                {"ip": "10.0.0.3", "nome": "pc"}]
        ports = {"10.0.0.2": [554], "10.0.0.1": [23, 7547], "10.0.0.3": []}
        f = nt.audit_ports(rows, scan_fn=lambda ip: ports[ip], gateway="10.0.0.1")
        self.assertEqual([lvl for lvl, _ in f], ["alto", "alto", "medio"])
        self.assertIn("[modem]", f[0][1])
        self.assertNotIn("10.0.0.3", " ".join(m for _, m in f))

    def test_stop(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(nt.audit_ports([{"ip": "1.1.1.1"}], scan_fn=lambda ip: [23], stop=stop), [])


WLAN = """SSID 1 : MinhaCasa
    Authentication : WPA2-Personal
    BSSID 1                 : aa:bb:cc:dd:ee:01
         Signal             : 90%
         Channel            : 6
SSID 2 : Vizinho
    BSSID 1                 : aa:bb:cc:dd:ee:02
         Sinal              : 70%
         Canal              : 6
    BSSID 2                 : aa:bb:cc:dd:ee:03
         Signal             : 40%
         Channel            : 1
SSID 3 : Cinco
    BSSID 1                 : aa:bb:cc:dd:ee:04
         Signal             : 80%
         Channel            : 36
"""


class WifiTest(unittest.TestCase):
    def test_parse(self):
        nets = nt.parse_wlan_networks(WLAN)
        self.assertEqual([(n["ssid"], n["channel"], n["signal"]) for n in nets],
                         [("MinhaCasa", 6, 90), ("Vizinho", 6, 70), ("Vizinho", 1, 40), ("Cinco", 36, 80)])

    def test_melhor_canal(self):
        best, load = nt.best_channel(nt.parse_wlan_networks(WLAN))
        self.assertEqual(best, 11)  # 6 e 1 estão cheios; o 11 não se sobrepõe a eles
        self.assertEqual(load[6], 160)  # 90 + 70; o canal 1 está a 5 de distância
        self.assertEqual(nt.best_channel([])[0], 1)

    def test_scan_sem_redes(self):
        if sys.platform != "win32":
            self.skipTest("só Windows")
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, b"nada", b""))
        self.assertEqual(nt.scan_wifi(run=run)[0], [])


class DnsTest(unittest.TestCase):
    def test_benchmark_ordena_e_detecta_sequestro(self):
        def ask(ip, name):
            if ip == "9.9.9.9":
                return (50.0, 0, 1)                      # responde até domínio falso
            if name.startswith("naoexiste"):
                return (5.0, 3, 0)                       # NXDOMAIN correto
            return ({"1.1.1.1": 10.0, "8.8.8.8": 30.0}[ip], 0, 1)
        res = nt.dns_benchmark({"A": "8.8.8.8", "B": "1.1.1.1", "C": "9.9.9.9"}, ask=ask)
        self.assertEqual([r["name"] for r in res], ["B", "A", "C"])
        self.assertEqual([r["hijack"] for r in res], [False, False, True])

    def test_sem_resposta(self):
        res = nt.dns_benchmark({"X": "1.2.3.4"}, ask=lambda ip, n: None)
        self.assertEqual((res[0]["ms"], res[0]["hijack"]), (None, False))

    def test_consulta_bem_formada(self):
        tid, pkt = nt._dns_query("google.com")
        self.assertEqual(pkt[:2], tid.to_bytes(2, "big"))
        self.assertTrue(pkt.endswith(b"\x06google\x03com\x00\x00\x01\x00\x01"))


class WolTest(unittest.TestCase):
    def test_pacote(self):
        p = nt.magic_packet("AA:BB:CC:00:11:22")
        self.assertEqual(len(p), 102)
        self.assertEqual(p[:6], b"\xff" * 6)
        self.assertEqual(p[6:12], bytes.fromhex("AABBCC001122"))
        self.assertEqual(nt.magic_packet("aa-bb-cc-00-11-22"), p)

    def test_mac_invalido(self):
        for bad in ("", "xx", "AA:BB:CC:00:11", None):
            with self.assertRaises(ValueError):
                nt.magic_packet(bad)

    def test_envio_usa_broadcast(self):
        with mock.patch.object(nt.socket, "socket") as sock:
            nt.send_wol("AA:BB:CC:00:11:22")
        sock.return_value.sendto.assert_called_once()
        self.assertEqual(sock.return_value.sendto.call_args[0][1], ("255.255.255.255", 9))


class ReachHintTest(unittest.TestCase):
    NET = __import__("ipaddress").ip_network("192.168.100.0/24")

    def test_modem_fora_da_rede(self):
        h = nt.reach_hint("10.0.0.1", self.NET, "192.168.100.12")
        self.assertIn("192.168.100.0/24", h)
        self.assertIn("10.0.0.1", h)
        self.assertIn("192.168.100.1", h)

    def test_mesma_rede_ou_sem_dados(self):
        self.assertEqual(nt.reach_hint("192.168.100.1", self.NET), "")
        self.assertEqual(nt.reach_hint("10.0.0.1", None), "")
        self.assertEqual(nt.reach_hint("não é ip", self.NET), "")


class ShutdownTest(unittest.TestCase):
    def test_reconhece_o_encerramento(self):
        import netscan
        e = RuntimeError("cannot schedule new futures after interpreter shutdown")
        self.assertTrue(netscan.shutting_down(None, e))
        stop = threading.Event()
        self.assertFalse(netscan.shutting_down(stop, RuntimeError("outro erro")))
        stop.set()
        self.assertTrue(netscan.shutting_down(stop, RuntimeError("outro erro")))


class IpChangeTest(unittest.TestCase):
    def test_troca_de_dono(self):
        prev = {"10.0.0.2": "AA:00", "10.0.0.3": "BB:00"}
        rows = [("10.0.0.2", "cc:00", "x"), ("10.0.0.3", "BB:00", "y"), ("10.0.0.4", "DD:00", "z")]
        changes, cur = nt.ip_owner_changes(prev, rows)
        self.assertEqual(changes, [("10.0.0.2", "AA:00", "CC:00")])
        self.assertEqual(cur["10.0.0.4"], "DD:00")

    def test_primeira_vez_sem_alerta(self):
        self.assertEqual(nt.ip_owner_changes({}, [("1.1.1.1", "AA", "")])[0], [])

    def test_duplicados_do_pc(self):
        run = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "10.0.0.9\r\n\r\n", ""))
        if sys.platform == "win32":
            self.assertEqual(nt.own_duplicate_ips(run=run), ["10.0.0.9"])
        self.assertEqual(nt.own_duplicate_ips(run=mock.Mock(side_effect=OSError)), [])


class UsageTest(unittest.TestCase):
    DEV = {"alias": "tv", "mac": "aa-bb-cc-00-11-22", "ip": "10.0.0.5", "rx_bytes": "1000",
           "tx_bytes": 500, "online": True}

    def test_mac_e_nome(self):
        self.assertEqual(nt.device_mac(self.DEV), "AA:BB:CC:00:11:22")
        self.assertEqual(nt.device_label(self.DEV), "tv")
        self.assertEqual(nt.device_label({"mac": "AA:BB:CC:00:11:22"}), "AA:BB:CC:00:11:22")

    def test_contadores(self):
        self.assertEqual(nt.find_counters(self.DEV), {"rx_bytes": 1000.0, "tx_bytes": 500.0})
        self.assertEqual(nt.find_counters({"online": True, "x": "abc", "rx": "n/a"}), {})

    def test_taxas(self):
        a = nt.snapshot_counters([self.DEV])
        b = nt.snapshot_counters([dict(self.DEV, rx_bytes=11000, tx_bytes=400)])  # tx zerou
        rows = nt.traffic_rates(a, b, 5)
        self.assertEqual(rows, [("tv", "AA:BB:CC:00:11:22", "rx_bytes", 2000.0)])
        self.assertEqual(nt.traffic_rates(a, b, 0), [])
        self.assertEqual(nt.traffic_rates({}, b, 5), [])

    def test_sem_contador(self):
        self.assertEqual(nt.snapshot_counters([{"mac": "AA:BB:CC:00:11:22", "online": True}]), {})

    def test_human(self):
        self.assertEqual(nt.human_rate(500), "500 B/s")
        self.assertEqual(nt.human_rate(2500), "2.5 KB/s")
        self.assertEqual(nt.human_rate(3_000_000), "3.0 MB/s")


class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.addCleanup(gc.collect)  # coleta aqui, na thread principal: o Tk cai se uma thread coletar uma Variable
        p = mock.patch.object(net_tools_ui.devices, "load_history",
                              return_value={"AA:BB:CC:00:11:22": {"apelido": "PC sala"}})
        p.start()
        self.addCleanup(p.stop)

    def _pump(self, cond):
        end = time.time() + 5
        while time.time() < end and not cond():
            self.root.update()
            time.sleep(0.02)
        self.assertTrue(cond())

    def test_latencia(self):
        w = net_tools_ui.NetToolsWindow(self.root, gateway="10.0.0.1")
        with mock.patch.object(net_tools_ui, "PING_COUNT", 3):
            w.run_latency(ping=lambda host: 5.0)
            self._pump(lambda: w.lat_verdict.cget("text"))
        self.assertIn("estável", w.lat_verdict.cget("text"))
        self.assertEqual(len(w.lat_tree.get_children()), 3)
        w.destroy()

    def test_seguranca_e_relatorio(self):
        w = net_tools_ui.NetToolsWindow(self.root, gateway="10.0.0.1")
        scan = lambda: [("10.0.0.1", "AA", "modem"), ("10.0.0.5", "BB", "cam")]
        audit = lambda rows, stop=None, gateway="": [("alto", "10.0.0.1 — porta 23: Telnet")]
        w.run_security(scan=scan, audit=audit)
        self._pump(lambda: w.sec_tree.get_children())
        html = w.build_report_html()
        self.assertIn("Telnet", html)
        self.assertIn("PC sala", html)
        w.destroy()

    def test_wol(self):
        w = net_tools_ui.NetToolsWindow(self.root)
        sent = []
        w.wol_tree.selection_set(w.wol_tree.get_children()[0])
        w.wake(send=sent.append)
        self.assertEqual(sent, ["AA:BB:CC:00:11:22"])
        w.wol_mac.set("zzz")
        w.wake()
        self.assertIn("inválido", w.wol_info.cget("text"))
        w.destroy()

    def test_dns(self):
        w = net_tools_ui.NetToolsWindow(self.root, gateway="10.0.0.1")
        w.run_dns(ask=lambda ip, n: (12.0, 3, 0) if n.startswith("naoexiste") else (12.0, 0, 1))
        self._pump(lambda: "Mais rápido" in w.dns_info.cget("text"))
        w.destroy()

    def test_ips(self):
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w = net_tools_ui.NetToolsWindow(self.root)
        with mock.patch.object(net_tools_ui.NetToolsWindow, "_ip_map_path",
                               return_value=Path(tmp.name) / "m.json"):
            w.run_ips(scan=lambda: [("10.0.0.2", "AA", "")], duplicates=lambda: [])
            self._pump(lambda: "Primeira" in w.ips_info.cget("text"))
            w.run_ips(scan=lambda: [("10.0.0.2", "BB", "")], duplicates=lambda: ["10.0.0.2"])
            self._pump(lambda: "CONFLITO" in w.ips_info.cget("text"))
        self.assertEqual(len(w.ips_tree.get_children()), 1)
        w.destroy()

    def test_uso_mostra_taxas(self):
        w = net_tools_ui.NetToolsWindow(self.root)
        w.USAGE_EVERY = 0.05
        n = {"i": 0}

        def sample():
            n["i"] += 1
            return [{"alias": "tv", "mac": "AA:BB:CC:00:11:22", "rx_bytes": n["i"] * 100000}]
        w.start_usage(sample=sample)
        self._pump(lambda: w.use_tree.get_children())
        w.stop_usage()
        w._use_thread.join(2)
        self.assertEqual(w.use_tree.item(w.use_tree.get_children()[0], "values")[0], "tv")
        w.destroy()

    def test_uso_modelo_sem_contador(self):
        w = net_tools_ui.NetToolsWindow(self.root)
        w.start_usage(sample=lambda: [{"alias": "tv", "mac": "AA:BB:CC:00:11:22", "online": True}])
        self._pump(lambda: "não informa" in w.use_info.cget("text"))
        self.assertIn("alias", w.use_info.cget("text"))
        w._use_thread.join(2)
        w.destroy()

    def test_uso_sem_modem_avisa(self):
        w = net_tools_ui.NetToolsWindow(self.root)
        with mock.patch.object(net_tools_ui.messagebox, "showwarning") as warn:
            w.start_usage()
        warn.assert_called_once()
        w.destroy()

    def test_fechar_a_janela_mae_para_as_varreduras(self):
        mae = tk.Toplevel(self.root)
        w = net_tools_ui.NetToolsWindow(mae)
        self.assertFalse(w._stop.is_set())
        mae.destroy()  # o Tk destrói a filha sem chamar _close
        self.root.update()
        self.assertTrue(w._stop.is_set())
        self.assertTrue(w._use_stop.is_set())

    def test_erro_de_encerramento_nao_vai_para_o_log_nem_para_a_tela(self):
        w = net_tools_ui.NetToolsWindow(self.root)
        got = []

        def work():
            raise RuntimeError("cannot schedule new futures after interpreter shutdown")
        with self.assertNoLogs(net_tools_ui.logger, level="ERROR"):
            w._bg(work, lambda r, e: got.append((r, e)))
            end = time.time() + 1
            while time.time() < end:
                self.root.update()
                time.sleep(0.02)
        self.assertEqual(got[0][0], None)  # terminou sem resultado; sem erro registrado
        w.destroy()

    def test_wifi(self):
        w = net_tools_ui.NetToolsWindow(self.root)
        w.run_wifi(scan=lambda: (nt.parse_wlan_networks(WLAN), ""))
        self._pump(lambda: "menos congestionado" in w.wifi_info.cget("text"))
        self.assertIn("11", w.wifi_info.cget("text"))
        w.destroy()


if __name__ == "__main__":
    unittest.main()
