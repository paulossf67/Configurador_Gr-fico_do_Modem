"""Perfil Vivo/Askey RTF3505VW: reconhecimento e login, com um servidor local que imita o modem.

O modem real tem a raiz '/' só com um frameset; o formulário está em webClient/login.html
(sem codificar a senha) e página interna sem sessão devolve um redirecionamento em JavaScript.
"""
import http.server
import os
import sys
import threading
import unittest
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import modem as M  # noqa: E402
from profiles import load_profiles  # noqa: E402

ROOT = ("<html><head><script>var curWebPage = 'login.html';"
        "if (window.top.location.href.search('instaladorvivofibra') >= 0) {}"
        "document.writeln(\"<frame src='webClient/\"+ curWebPage + \"'>\");</script></head></html>")
BOUNCE = "<html><script>\nwindow.top.location = \"/\";\n</script>"
STATUS = '<html><a href="settings-wireless-network.html">Rede Wi-Fi</a> status ok</html>'


class FakeAskey:
    def __init__(self, user="admin", password="etiqueta"):
        self.user, self.password, self.posts, self.session = user, password, [], False
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, cookie=None):
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(data)))
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                # O modem real entrega o cookie de sessão em qualquer página, não só na raiz.
                cookie = None if "sessionID=" in (self.headers.get("Cookie") or "") else "sessionID=123; path=/"
                if self.path == "/":
                    return self._send(ROOT, cookie)
                if self.path.startswith("/webClient/") and not outer.session:
                    return self._send(BOUNCE, cookie)
                self._send(STATUS, cookie)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
                outer.posts.append((self.path, form))
                ok = (self.path == "/webClient/login.cgi" and "sessionID=123" in (self.headers.get("Cookie") or "")
                      and form.get("loginUsername") == outer.user
                      and form.get("loginPassword") == outer.password)
                outer.session = ok
                self._send(STATUS if ok else BOUNCE)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class VivoAskey3505Test(unittest.TestCase):
    def setUp(self):
        self.prof = next(p for p in load_profiles() if p.id == "vivo-askey-rtf3505vw")
        self.fake = FakeAskey()
        self.addCleanup(self.fake.close)
        self.modem = M.Modem("127.0.0.1", self.prof, timeout=5)
        self.modem.base = f"http://127.0.0.1:{self.fake.port}/"

    def test_perfil_e_reconhecido_pela_pagina_inicial(self):
        found, how = M._match_profile(ROOT, {}, load_profiles())
        self.assertEqual((found.id, how), ("vivo-askey-rtf3505vw", "assinatura"))

    def test_perfil_antigo_nao_rouba_a_deteccao(self):
        found, _ = M._match_profile("<html>te_acceso_router</html>", {}, load_profiles())
        self.assertEqual(found.id, "vivo-askey-rtf8225vw")

    def test_login_certo_conecta_e_monta_o_menu(self):
        self.assertTrue(self.modem.login("admin", "etiqueta"))
        path, form = self.fake.posts[0]
        self.assertEqual(path, "/webClient/login.cgi")
        self.assertEqual(form, {"loginUsername": "admin", "loginPassword": "etiqueta"})  # sem XOR
        self.assertTrue(self.prof.pages)

    def test_senha_errada_vira_erro_de_senha(self):
        with self.assertRaises(M.AuthError):
            self.modem.login("admin", "errada")

    def test_depois_de_conectar_as_paginas_abrem(self):
        self.modem.login("admin", "etiqueta")
        self.assertIn("status ok", self.modem.get("webClient/index.html"))


if __name__ == "__main__":
    unittest.main()
