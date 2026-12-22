import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from fake_modem import FakeModem  # noqa: E402

import security  # noqa: E402
from modem import Modem, ModemError, parse_forms  # noqa: E402
from profiles import Profile  # noqa: E402


def make(fake):
    prof = Profile(id="fake", name="Falso", host="127.0.0.1", login_kind="auto",
                   start_page="index.html", pages={"Wi-Fi": "wifi.html"})
    m = Modem("127.0.0.1", prof, timeout=5)
    m.base = f"http://127.0.0.1:{fake.port}/"
    return m


class IntegrationTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeModem()
        self.addCleanup(self.fake.close)

    def test_login_ok_e_pagina(self):
        m = make(self.fake)
        self.assertTrue(m.login("admin", "segredo"))
        forms = parse_forms(m.get("wifi.html"))
        self.assertEqual(forms[0].fields[0].value, "Casa")

    def test_login_senha_errada(self):
        with self.assertRaises(ModemError):
            make(self.fake).login("admin", "errada")

    def test_submit_envia_campos(self):
        m = make(self.fake)
        m.login("admin", "segredo")
        form = parse_forms(m.get("wifi.html"))[0]
        m.submit("wifi.html", form, {"ssid": "Nova", "enable": "1"})
        self.assertEqual(self.fake.posts[-1], ("/wifi.html", {"ssid": "Nova", "enable": "1"}))

    def test_auditoria_roda_no_modem_falso(self):
        m = make(self.fake)
        m.login("admin", "segredo")
        self.assertEqual(security.run_audit(m), [])

    def test_recusa_url_de_outro_host(self):
        m = make(self.fake)
        with self.assertRaises(ModemError):
            m.get("http://8.8.8.8/painel")

    def test_recusa_redirecionamento_para_fora(self):
        m = make(self.fake)
        with self.assertRaises(ModemError):
            m.get("redir")


if __name__ == "__main__":
    unittest.main()


class PerfilExternoTest(unittest.TestCase):
    def test_perfil_com_ip_publico_e_recusado(self):
        import json
        import tempfile
        from pathlib import Path

        import profiles
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "mau.json").write_text(json.dumps(
                {"id": "mau", "name": "Mau", "host": "8.8.8.8"}), encoding="utf-8")
            (Path(d) / "bom.json").write_text(json.dumps(
                {"id": "bom", "name": "Bom", "host": "192.168.1.1",
                 "pages": {"A": "a.html"}}), encoding="utf-8")
            ids = [p.id for p in profiles.load_profiles(d)]
        self.assertIn("bom", ids)
        self.assertNotIn("mau", ids)
        self.assertTrue(any("fora da rede local" in m for _p, m in profiles.INVALID_PROFILES))


class TodosOsDriversTest(unittest.TestCase):
    def test_cada_perfil_cria_modem_com_lock_e_cache(self):
        """Regressão: drivers que não chamam Modem.__init__ (Intelbras) quebravam em _lock."""
        import profiles
        from modem import make_modem
        for p in profiles.load_profiles():
            m = make_modem(p.host, p)
            with m._lock:           # RLock disponível
                with m._lock:       # reentrante
                    pass
            m.clear_cache()
            self.assertEqual(m.__dict__.get("_page_cache"), {})
