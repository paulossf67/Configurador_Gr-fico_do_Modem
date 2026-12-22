"""Testes do monitor de conexão, do histórico de quedas e da leitura de UPnP (sem rede)."""
import gc
import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import conn_monitor as cm  # noqa: E402
import net_tools_ui  # noqa: E402
import upnp  # noqa: E402

T0 = datetime(2026, 1, 1, 12, 0, 0)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


class TrackerTest(unittest.TestCase):
    def test_queda_e_volta(self):
        t = cm.OutageTracker(fails_needed=3)
        self.assertIsNone(t.feed(False, at(0)))
        self.assertIsNone(t.feed(False, at(15)))
        self.assertEqual(t.feed(False, at(30)), ("down", at(0)))   # começa na 1ª falha
        self.assertIsNone(t.feed(False, at(45)))                     # não repete o aviso
        self.assertEqual(t.feed(True, at(60)), ("up", at(0), at(60)))
        self.assertFalse(t.is_down)

    def test_falha_isolada_nao_conta(self):
        t = cm.OutageTracker(fails_needed=3)
        for i, ok in enumerate([False, False, True, False, False, True]):
            self.assertIsNone(t.feed(ok, at(i * 15)))


class HistoryTest(unittest.TestCase):
    def test_registro_completo(self):
        out = []
        cm.record_event(out, ("down", at(0)))
        self.assertEqual(out[0]["end"], None)
        cm.record_event(out, ("up", at(0), at(125)))
        self.assertEqual((out[0]["end"], out[0]["seconds"]), ("2026-01-01T12:02:05", 125))
        self.assertEqual(len(out), 1)

    def test_up_sem_down_registrado(self):  # programa reaberto no meio da queda
        out = cm.record_event([], ("up", at(0), at(60)))
        self.assertEqual(out[0]["seconds"], 60)

    def test_duracao_humana(self):
        self.assertEqual(cm.human_duration(None), "em andamento")
        self.assertEqual(cm.human_duration(45), "45 s")
        self.assertEqual(cm.human_duration(125), "2 min 5 s")
        self.assertEqual(cm.human_duration(3900), "1 h 5 min")

    def test_resumo_7_dias(self):
        now = at(0)
        out = [{"start": (now - timedelta(days=10)).strftime(cm._FMT), "end": "x", "seconds": 999},
               {"start": (now - timedelta(days=1)).strftime(cm._FMT), "end": "x", "seconds": 100},
               {"start": (now - timedelta(minutes=5)).strftime(cm._FMT), "end": None, "seconds": None},
               {"start": "lixo"}]
        self.assertEqual(cm.summarize(out, 7, now), (2, 100 + 300))

    def test_arquivo_ida_e_volta_e_corrompido(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "q.json"
            self.assertEqual(cm.load_outages(p), [])
            cm.save_outages(p, [{"start": "2026-01-01T00:00:00", "end": None, "seconds": None}])
            self.assertEqual(len(cm.load_outages(p)), 1)
            p.write_text("{não é json", encoding="utf-8")
            self.assertEqual(cm.load_outages(p), [])
            p.write_text('{"a": 1}', encoding="utf-8")
            self.assertEqual(cm.load_outages(p), [])

    def test_config(self):
        self.assertEqual(cm.normalize_cfg(None)["enabled"], False)
        self.assertEqual(cm.normalize_cfg({"interval_seconds": 1})["interval_seconds"], 5)
        self.assertEqual(cm.normalize_cfg({"interval_seconds": "x"})["interval_seconds"], 15)
        self.assertEqual(cm.normalize_cfg({"interval_seconds": 99999})["interval_seconds"], 600)


class MonitorTest(unittest.TestCase):
    def test_destino_que_bloqueia_ping_nao_e_queda(self):
        pings = {"8.8.8.8": 20.0, "1.1.1.1": None, "9.9.9.9": None}
        m = cm.ConnectivityMonitor(Path("x"), ping=lambda h: pings[h])
        self.assertTrue(m.probe())

    def test_passos_gravam_e_avisam(self):
        with tempfile.TemporaryDirectory() as d:
            path, events, up = Path(d) / "q.json", [], {"v": False}
            clock = iter(at(i * 15) for i in range(20))
            m = cm.ConnectivityMonitor(path, on_event=lambda k, i: events.append(k),
                                       ping=lambda h: 5.0 if up["v"] else None, clock=lambda: next(clock))
            for _ in range(3):
                m.step()
            up["v"] = True
            m.step()
            self.assertEqual(events, ["down", "up"])
            saved = cm.load_outages(path)
            self.assertEqual((len(saved), saved[0]["seconds"]), (1, 45))

    def test_aviso_com_defeito_nao_derruba(self):
        with tempfile.TemporaryDirectory() as d:
            m = cm.ConnectivityMonitor(Path(d) / "q.json", on_event=mock.Mock(side_effect=ValueError),
                                       ping=lambda h: None, clock=lambda: T0)
            m.tracker.fails_needed = 1
            m.step()  # não levanta


DESC = """<root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceList><device><deviceList><device>
<serviceList><service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType>
<controlURL>/ctl/IPConn</controlURL></service></serviceList></device></deviceList></device></deviceList></device></root>"""

ENTRY = ("<NewInternalPort>22000</NewInternalPort><NewInternalClient>10.0.0.5</NewInternalClient>"
         "<NewProtocol>TCP</NewProtocol><NewEnabled>1</NewEnabled><NewExternalPort>22234</NewExternalPort>"
         "<NewPortMappingDescription>Sync</NewPortMappingDescription>")


class UpnpTest(unittest.TestCase):
    def test_find_control(self):
        self.assertEqual(upnp.find_control(DESC, "http://10.0.0.1:5000/d.xml"),
                         ("http://10.0.0.1:5000/ctl/IPConn", "urn:schemas-upnp-org:service:WANIPConnection:1"))
        self.assertEqual(upnp.find_control("<x/>", "http://a/"), ("", ""))
        self.assertEqual(upnp.find_control("não é xml", "http://a/"), ("", ""))

    def test_lista_ate_o_erro_713(self):
        calls = []

        def fake_http(url, data=None, headers=None):
            calls.append(url)
            if data is None:
                return 200, DESC
            return (200, ENTRY) if len(calls) <= 3 else (500, "713")
        maps, err = upnp.list_mappings("http://10.0.0.1:5000/d.xml", http_fn=fake_http)
        self.assertEqual(err, "")
        self.assertEqual(len(maps), 2)
        self.assertEqual(maps[0], {"externa": "22234", "protocolo": "TCP", "ip": "10.0.0.5",
                                   "interna": "22000", "descricao": "Sync", "ativo": True})

    def test_sem_modem_e_sem_servico(self):
        self.assertIn("Nenhum modem", upnp.list_mappings(discover_fn=lambda: "")[1])
        self.assertIn("não oferece", upnp.list_mappings("http://a/", http_fn=lambda *a, **k: (200, "<x/>"))[1])

    def test_erro_de_rede(self):
        def boom(*a, **k):
            raise OSError("sem rota")
        self.assertIn("sem rota", upnp.list_mappings("http://a/", http_fn=boom)[1])


class WindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.addCleanup(gc.collect)  # coleta aqui, na thread principal: o Tk cai se uma thread coletar uma Variable
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(cm, "user_path", return_value=Path(self.tmp.name) / "q.json")
        p.start()
        self.addCleanup(p.stop)

    def _pump(self, cond):
        end = time.time() + 5
        while time.time() < end and not cond():
            self.root.update()
            time.sleep(0.02)
        self.assertTrue(cond())

    def test_aba_quedas(self):
        cm.save_outages(cm.user_path(), [{"start": datetime.now().strftime(cm._FMT),
                                          "end": None, "seconds": None}])
        state = {"on": False}
        w = net_tools_ui.NetToolsWindow(self.root, monitor=(lambda: state["on"],
                                                            lambda v: state.update(on=v)))
        self.assertEqual(len(w.out_tree.get_children()), 1)
        self.assertIn("1 queda", w.out_info.cget("text"))
        w.mon_var.set(True)
        w._toggle_monitor()
        self.assertTrue(state["on"])
        with mock.patch.object(net_tools_ui.messagebox, "askyesno", return_value=True):
            w.clear_outages()
        self.assertEqual(len(w.out_tree.get_children()), 0)
        w.destroy()

    def test_aba_upnp(self):
        w = net_tools_ui.NetToolsWindow(self.root)
        w.run_upnp(lister=lambda: ([{"externa": "1", "protocolo": "TCP", "ip": "10.0.0.2",
                                     "interna": "2", "descricao": "x", "ativo": True}], ""))
        self._pump(lambda: w.upnp_tree.get_children())
        self.assertIn("1 porta", w.upnp_info.cget("text"))
        w.destroy()


if __name__ == "__main__":
    unittest.main()
