import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import modem as M  # noqa: E402
from intelbras import IntelbrasModem  # noqa: E402
from profiles import INTELBRAS_GF1200  # noqa: E402


def make(call):
    m = IntelbrasModem("10.0.0.1", INTELBRAS_GF1200)
    m._call = call
    return m


class IntelbrasErrosTipadosTest(unittest.TestCase):
    def test_senha_errada_e_auth_error(self):
        with self.assertRaises(M.AuthError) as cm:
            make(lambda *a, **k: (401, "texto")).login("admin", "x")
        self.assertNotIsInstance(cm.exception, M.LockedError)

    def test_tentativas_restantes(self):
        m = make(lambda *a, **k: (401, {"code": "attempts_left", "message": "2"}))
        with self.assertRaises(M.AuthError) as cm:
            m.login("admin", "x")
        self.assertIn("2", str(cm.exception))

    def test_bloqueio_traz_os_segundos(self):
        m = make(lambda *a, **k: (401, {"code": "max_attempts", "message": "120"}))
        with self.assertRaises(M.LockedError) as cm:
            m.login("admin", "x")
        self.assertEqual(cm.exception.seconds, 120)

    def test_sem_rede_e_network_error(self):
        m = IntelbrasModem("10.0.0.1", INTELBRAS_GF1200, timeout=1)
        with mock.patch("urllib.request.urlopen", side_effect=OSError("recusou")):
            with self.assertRaises(M.NetworkError):
                m._call("session")

    def test_401_depois_do_login_e_sessao_expirada(self):
        m = make(lambda *a, **k: (401, None))
        with self.assertRaises(M.SessionExpired):
            m._get("device")


if __name__ == "__main__":
    unittest.main()
