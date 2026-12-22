"""Modem falso: servidor HTTP local que imita um painel com login e formulário."""
import http.server
import threading
import urllib.parse

LOGIN = ('<html><form action="/login" method="post"><input type="text" name="user">'
         '<input type="password" name="pass"></form></html>')
HOME = '<html><a href="wifi.html">Wi-Fi</a> <a href="logout.html">Sair</a></html>'
WIFI = ('<html><form action="/wifi.html" method="post">'
        '<input type="text" name="ssid" value="Casa">'
        '<input type="checkbox" name="enable" value="1" checked></form></html>')


class FakeModem:
    def __init__(self, user="admin", password="segredo"):
        self.user, self.password = user, password
        self.posts = []      # (caminho, dict) de cada POST recebido
        self.logged = False
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, cookie=None):
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path.startswith("/redir"):
                    self.send_response(302)
                    self.send_header("Location", "http://8.8.8.8/roubo")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if not outer.logged:
                    return self._send(LOGIN)
                self._send(WIFI if self.path.startswith("/wifi") else HOME)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
                outer.posts.append((self.path, form))
                if self.path == "/login":
                    outer.logged = form.get("user") == outer.user and form.get("pass") == outer.password
                    return self._send(HOME if outer.logged else LOGIN, "sid=1; Path=/")
                self._send(WIFI)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
