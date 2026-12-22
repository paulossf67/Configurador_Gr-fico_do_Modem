import socket
import tempfile
import threading
import unittest
from pathlib import Path

import devices
import oui


class OuiTest(unittest.TestCase):
    def test_privado(self):
        self.assertTrue(oui.is_private("DA:A1:19:00:00:01"))
        self.assertFalse(oui.is_private("B8:27:EB:00:00:01"))
        self.assertTrue(oui.vendor("DA:A1:19:00:00:01").startswith("MAC privado"))

    def test_builtin(self):
        self.assertEqual(oui.vendor("b8-27-eb-12-34-56"), "Raspberry Pi")
        self.assertEqual(oui.vendor("lixo"), "")


class DevicesTest(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(devices.classify("", "", (), True), "Roteador/modem")
        self.assertEqual(devices.classify("", "", (9100,)), "Impressora")
        self.assertEqual(devices.classify("", "Galaxy-S23", ()), "Celular/tablet")
        self.assertEqual(devices.classify("", "", (554,)), "Câmera")

    def test_historico_novos(self):
        h = {}
        rows = [{"mac": "AA:BB:CC:DD:EE:01"}, {"mac": "(este computador)"}]
        self.assertEqual(devices.update_history(h, rows), {"AA:BB:CC:DD:EE:01"})
        self.assertEqual(devices.update_history(h, rows), set())
        devices.set_nickname(h, "AA:BB:CC:DD:EE:01", " TV ")
        self.assertEqual(h["AA:BB:CC:DD:EE:01"]["apelido"], "TV")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "h.json"
            devices.save_history(h, p)
            self.assertEqual(devices.load_history(p), h)

    def test_scan_ports(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        try:
            self.assertEqual(devices.scan_ports("127.0.0.1", [port], timeout=1), [port])
        finally:
            srv.close()

    def test_export(self):
        rows = [{"ip": "192.168.0.2", "mac": "AA:BB:CC:DD:EE:01", "nome": "<x>", "apelido": "TV"}]
        with tempfile.TemporaryDirectory() as d:
            devices.export_csv(rows, Path(d) / "a.csv")
            devices.export_html(rows, Path(d) / "a.html")
            self.assertIn("192.168.0.2", (Path(d) / "a.csv").read_text(encoding="utf-8-sig"))
            self.assertIn("&lt;x&gt;", (Path(d) / "a.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
