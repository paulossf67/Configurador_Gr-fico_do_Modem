"""Cliente HTTP para a interface web do modem Vivo Askey RTF8225VW.

Login confirmado a partir do próprio JavaScript do modem (login.js/tools.js):
usuário e senha são XOR 0x1F caractere a caractere e enviados por POST para
/cgi-bin/te_acceso_router.cgi. As demais páginas são lidas de forma genérica
(formulários detectados automaticamente), sem endereços inventados.
"""
import http.cookiejar
import logging
import re
import threading
import time
import ssl
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

from profiles import COMMON_HOSTS, GENERIC, is_local_host

logger = logging.getLogger(__name__)

_SENSITIVE_NAMES = ("pass", "key", "psk", "senha")


def _xor(s, key):
    return "".join(chr(ord(c) ^ key) for c in s) if key else s


def _urlencode(data):
    """Codifica dict de formulário para bytes.

    Tenta latin-1 primeiro (compatível com os modems brasileiros e com o
    XOR 0x1F, que gera bytes latin-1); se algum caractere não couber em
    latin-1 (ex.: emoji no SSID), usa utf-8 em vez de estourar
    UnicodeEncodeError. POST e GET usam o mesmo helper.
    """
    try:
        return urllib.parse.urlencode(data, encoding="latin-1").encode("ascii")
    except UnicodeEncodeError:
        logger.debug("Caractere fora do latin-1; usando utf-8 para codificar o formulário.")
        return urllib.parse.urlencode(data, encoding="utf-8").encode("ascii")


def sanitize_html(html):
    """Mascara dados sensíveis de uma página do modem antes de exportar.

    Remove/mascara: valores de senha (input type=password e inputs cujo
    name contenha pass/key/psk/senha), números de série (serial com 8+
    alfanuméricos) e senhas em JavaScript (password/pass/psk/senha
    seguidos de : ou = e uma string entre aspas).
    """
    if not html:
        return html

    def _mask_input(m):
        tag = m.group(0)
        attrs = tag.lower()
        type_m = re.search(r"""type\s*=\s*["']?([a-z]+)""", attrs)
        name_m = re.search(r"""name\s*=\s*["']?([^"'\s>]+)""", attrs)
        is_password = type_m and type_m.group(1) == "password"
        name = name_m.group(1) if name_m else ""
        sensitive_name = any(s in name for s in _SENSITIVE_NAMES)
        if not (is_password or sensitive_name):
            return tag
        # value="..." / value='...' / value=sem-aspas -> value="***"
        tag = re.sub(r"""(?i)(value\s*=\s*")[^"]*(")""", r"\1***\2", tag)
        tag = re.sub(r"""(?i)(value\s*=\s*')[^']*(')""", r"\1***\2", tag)
        tag = re.sub(r"""(?i)(value\s*=\s*)(?![\"'])[^\s>]+""", r"\1***", tag)
        return tag

    html = re.sub(r"(?is)<input\b[^>]*>", _mask_input, html)
    # Números de série: "serial ...: ABC123456789" -> "***"
    html = re.sub(r"(?i)(serial[^<>\n]{0,40}?[:=>'\"\s])([A-Z0-9]{8,})", r"\1***", html)
    # Senhas em JavaScript: password = "segredo" / password: 'segredo'
    html = re.sub(
        r"""(?i)((?:password|passwd|pass|psk|senha)\s*[:=]\s*["'])[^"']+""",
        r"\1***", html)
    return html


class Field:
    def __init__(self, name, kind, value="", label="", options=None, checked=False):
        self.name, self.kind, self.value = name, kind, value
        self.label, self.options, self.checked = label, options or [], checked


class Form:
    def __init__(self, action, method):
        self.action, self.method, self.fields = action, method, []


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms, self.cur, self.sel, self.last_text = [], None, None, ""
        self._opt = None
        self._ta = None
        self._skip = 0

    def handle_starttag(self, tag, a):
        a = {k: (v or "") for k, v in a}
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "form":
            self.last_text = ""
            self.cur = Form(a.get("action", ""), a.get("method", "get").lower())
            self.forms.append(self.cur)
        elif self.cur is None:
            return
        elif tag == "input":
            t = a.get("type", "text").lower()
            if a.get("name") and t not in ("button", "submit", "image", "reset"):
                self.cur.fields.append(Field(a["name"], t, a.get("value", ""),
                                             self.last_text, checked="checked" in a))
        elif tag == "select" and a.get("name"):
            self.sel = Field(a["name"], "select", "", self.last_text)
            self.cur.fields.append(self.sel)
        elif tag == "option" and self.sel is not None:
            # "value" in a distingue opção sem value (usa o texto) de
            # value="" explícito. O dict a traz "" nos dois casos.
            has_value = "value" in a
            self._opt = [a.get("value") if has_value else None, "",
                         "selected" in a]
            if "selected" in a:
                # Valor provisório; o texto só é conhecido no fim da tag.
                self.sel.value = a.get("value") if has_value else ""
        elif tag == "textarea" and a.get("name"):
            self._ta = Field(a["name"], "textarea", "", self.last_text)
            self.cur.fields.append(self._ta)

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag == "form":
            self.cur = None
            self.sel = None
            self._ta = None
            self.last_text = ""
        elif tag == "select":
            self.sel = None
        elif tag == "textarea":
            self._ta = None
        elif tag == "option" and self._opt and self.sel is not None:
            v, txt, selected = self._opt
            value = v if v is not None else txt.strip()
            self.sel.options.append((value, txt.strip()))
            if selected:
                self.sel.value = value
            elif not self.sel.options[:-1] and self.sel.value == "":
                # Sem <option selected>: o padrão do navegador é a
                # primeira opção, não "".
                self.sel.value = value
            self._opt = None

    def handle_data(self, data):
        if self._skip:
            return
        if self._ta is not None:
            self._ta.value += data
            return
        t = data.strip()
        if self._opt is not None:
            self._opt[1] += data
        elif t:
            self.last_text = t.rstrip(":")


def parse_forms(html):
    p = _Parser()
    p.feed(html)
    return [f for f in p.forms if f.fields]


def html_to_text(html):
    html = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    html = re.sub(r"(?i)</(tr|p|div|h\d|li)>|<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</t[dh]>", "  |  ", html)
    text = re.sub(r"<[^>]+>", "", html)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
            .replace("&lt;", "<").replace("&gt;", ">"))
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in text.splitlines()]
    return "\n".join(l for l in lines if l)


class ModemError(Exception):
    pass


class AuthError(ModemError):
    """Usuário ou senha recusados pelo modem."""


class SessionExpired(AuthError):
    """A sessão com o modem expirou (o modem pede login de novo)."""

    def __init__(self, message="Sessão expirada. Conecte-se novamente."):
        super().__init__(message)


class LockedError(AuthError):
    """O modem bloqueou o login por excesso de tentativas (seconds = espera)."""

    def __init__(self, message, seconds=0):
        super().__init__(message)
        self.seconds = seconds


class NetworkError(ModemError):
    """Não foi possível falar com o modem (sem rede, IP errado, desligado)."""


_MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")


def _normalize_mac(mac):
    """Valida e normaliza um endereço MAC ("aa-bb-..." -> "AA:BB:...")."""
    mac = (mac or "").strip().upper().replace("-", ":")
    if not _MAC_RE.match(mac):
        raise ModemError(f"Endereço MAC inválido: {mac!r}.")
    return mac


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self._href, self._txt = [], None, ""

    def handle_starttag(self, tag, a):
        if tag == "a":
            self._href, self._txt = dict(a).get("href"), ""

    def handle_data(self, d):
        if self._href is not None:
            self._txt += d

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._txt.strip(), self._href))
            self._href = None


class _LocalRedirects(urllib.request.HTTPRedirectHandler):
    """Segue redirecionamentos só se o destino também for do modem/rede local."""

    def __init__(self, modem):
        self._modem = modem

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._modem._check_local(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Modem:
    # Atributos usados pelo registry de drivers (drivers/registry.py).
    custom = False  # True só para drivers com telas próprias (ex.: Intelbras)
    SIGNATURES: list = []  # strings que identificam este modem no HTML/cabeçalhos

    def __init__(self, host="192.168.15.1", profile=None, timeout=10):
        self.profile = profile or GENERIC
        self.host = host
        self.timeout = timeout
        # Esquema do perfil ("http", "https" ou "auto"). "auto" começa
        # com https e cai para http na primeira falha de conexão (em _open).
        self.scheme = getattr(profile, "scheme", "http") or "http"
        if self.scheme not in ("http", "https", "auto"):
            self.scheme = "http"
        self._https_fallback_done = False
        if self.scheme in ("https", "auto"):
            self.base = f"https://{host}/"
            # Certificado autoassinado: modems usam certificados gerados
            # por eles mesmos, que nenhuma autoridade reconhece. Aceitar
            # aqui só faz sentido porque a conexão é com um aparelho na
            # rede local do usuário — nunca use este contexto para um
            # servidor na internet.
            self._ssl_context = ssl._create_unverified_context()
        else:
            self.base = f"http://{host}/"
            self._ssl_context = None
        self.jar = http.cookiejar.CookieJar()
        self._handlers = [urllib.request.HTTPCookieProcessor(self.jar),
                          _LocalRedirects(self)]
        if self._ssl_context is not None:
            self._handlers.append(
                urllib.request.HTTPSHandler(context=self._ssl_context))
        self.opener = urllib.request.build_opener(*self._handlers)
        self.pages = dict(self.profile.pages)
        self.last_challenge = ""
        self.last_headers = {}  # cabeçalhos da última resposta (fingerprint)

    @property
    def _lock(self):
        """RLock das requisições. UI, agendador e janela de aparelhos usam o mesmo
        modem em threads diferentes. Criado sob demanda para que drivers que não
        chamam Modem.__init__ (ex.: Intelbras) também funcionem."""
        lock = self.__dict__.get("_lock_obj")
        if lock is None:
            lock = self.__dict__.setdefault("_lock_obj", threading.RLock())
        return lock

    def _check_local(self, url):
        """Recusa URLs fora da rede local: perfis de terceiros não podem
        mandar usuário, senha e cookies para a internet.

        Só permite o destino se o host for IP privado, loopback ou
        link-local, ou "localhost" (ver profiles.is_local_host). O
        host do perfil NÃO é aceito por si só: a versão enviada
        aceitava qualquer URL cujo host fosse igual a self.host, e um
        perfil com host "evil.com" passaria e mandaria a senha para
        a internet.

        Limitação: o driver tplink_new (drivers/tplink_new.py) fala
        com o modem pela biblioteca tplinkrouterc6u, que usa requests
        direto e não passa por _open — a trava não o cobre. O host
        dele continua sendo validado na carga do perfil
        (profiles.load_profiles), mas um host trocado depois da carga
        não seria barrado ali.
        """
        host = urllib.parse.urlparse(url).hostname or ""
        if not is_local_host(host):
            raise ModemError(f"Endereço bloqueado por segurança: {host or url}. "
                             "O perfil só pode falar com o modem na rede local.")

    def _open(self, url, data=None):
        with self._lock:
            return self._open_locked(url, data)

    def _open_locked(self, url, data=None):
        if not url.startswith("http"):
            url = urllib.parse.urljoin(self.base, url)
        self._check_local(url)
        body = _urlencode(data) if data is not None else None
        req = urllib.request.Request(url, body, {"Referer": self.base})
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                if r.headers:
                    self.last_headers = dict(r.headers)
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            self.last_challenge = e.headers.get("WWW-Authenticate", "")
            if e.headers:
                try:
                    self.last_headers = dict(e.headers)
                except Exception:  # noqa: BLE001
                    pass
            if e.code in (401, 403):
                raise AuthError("Acesso negado: usuário ou senha inválidos.") from e
            logger.warning("Modem %s respondeu com erro HTTP %s", self.host, e.code)
            raise ModemError(f"O modem respondeu com erro {e.code}.") from e
        except (urllib.error.URLError, OSError) as e:
            # scheme "auto": o modem pode não ter https; tenta http uma vez.
            if (self.scheme == "auto" and not self._https_fallback_done
                    and url.startswith("https://")):
                self._https_fallback_done = True
                self.base = f"http://{self.host}/"
                logger.info("Modem %s sem https; tentando http.", self.host)
                return self._open_locked(url.replace("https://", "http://", 1), data)
            # DEBUG: a busca automática ("Procurar modem") tenta vários IPs que não
            # existem; quem conecta de verdade já recebe o erro na tela e no log.
            logger.debug("Falha de rede com o modem %s: %s", self.host, e)
            raise NetworkError(f"Não foi possível falar com o modem: {getattr(e, 'reason', e)}") from e

    def get(self, page):
        return self._open(page)

    def get_cached(self, page, max_age=60):
        """Como get(), mas reaproveita a página lida há menos de max_age segundos.

        Para leituras repetidas (segurança, resumo). Qualquer envio, login
        ou logout limpa o cache, então nunca mostra dado velho depois de mudar algo.
        """
        cache = self.__dict__.setdefault("_page_cache", {})
        hit = cache.get(page)
        if hit and time.monotonic() - hit[0] < max_age:
            return hit[1]
        html = self.get(page)
        cache[page] = (time.monotonic(), html)
        return html

    def clear_cache(self):
        self.__dict__.setdefault("_page_cache", {}).clear()

    def _needs_login(self, html):
        p = self.profile
        if p.logged_out_marker:
            return p.logged_out_marker in html
        return any(f.kind == "password" for form in parse_forms(html) for f in form.fields)

    def identify(self):
        """Baixa a página inicial (usado na detecção automática)."""
        try:
            return self._open(self.profile.start_page or "")
        except ModemError:
            if self.last_challenge:  # pede login já na raiz (comum em TP-Link antigo)
                return self.last_challenge
            raise

    def login(self, user, password):
        self.clear_cache()
        p = self.profile
        if p.login_kind == "basic":
            mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            mgr.add_password(None, self.base, user, password)
            # Não acumular HTTPBasicAuthHandler a cada login: remove o
            # antigo antes de acrescentar o novo.
            self._handlers = [h for h in self._handlers
                              if not isinstance(h, urllib.request.HTTPBasicAuthHandler)]
            self._handlers.append(urllib.request.HTTPBasicAuthHandler(mgr))
            self.opener = urllib.request.build_opener(*self._handlers)
            self.get(p.start_page)
        else:
            home = self.get(p.start_page)
            if p.login_kind == "form":
                url, data = p.login_url, dict(p.login_extra)
                data[p.user_field] = _xor(user, p.xor)
                data[p.pass_field] = _xor(password, p.xor)
            else:
                url, data = self._auto_form(home, user, password)
            self._open(url, data)
        html = self.get(p.start_page)
        if p.login_kind != "basic" and self._needs_login(html):
            m = re.search(r"bruteTime = '(\d+)'", html)
            if m and int(m.group(1)) > 0:
                raise LockedError(f"Muitas tentativas. Aguarde {m.group(1)} segundos.",
                                  int(m.group(1)))
            raise AuthError("Usuário ou senha inválidos.")
        if not self.pages:
            self.pages = self.discover(html)
        return True

    def _auto_form(self, html, user, password):
        for form in parse_forms(html):
            pw = next((f for f in form.fields if f.kind == "password"), None)
            if not pw:
                continue
            data = {f.name: f.value for f in form.fields if f.kind == "hidden"}
            idx = form.fields.index(pw)
            before = [f for f in form.fields[:idx] if f.kind in ("text", "email")]
            # Prefere o campo cujo name indica usuário/login; senão, o
            # último text/email antes da senha (comportamento anterior).
            uf = next((f for f in before
                       if any(k in f.name.lower() for k in ("user", "login", "username"))),
                      None)
            if uf is None:
                uf = next(reversed(before), None)
            if uf:
                data[uf.name] = user
            data[pw.name] = password
            return urllib.parse.urljoin(self.base, form.action or ""), data
        raise ModemError("Não encontrei a tela de login deste modem. "
                         "Tente outro perfil ou adicione um perfil novo.")

    def discover(self, html):
        """Monta o menu a partir dos links da página inicial."""
        lp = _Links()
        lp.feed(html)
        pages = {}
        seen_hrefs = set()
        for text, href in lp.links:
            h = href.split("#")[0]
            if (not h or h.startswith(("javascript", "mailto"))
                    or not re.search(r"\.(asp|aspx|html?|php|cgi|jsp|lp)(\?|$)", h, re.I)
                    or "logout" in h.lower()):
                continue
            if h.startswith("http") and self.host not in h:
                continue
            if h in seen_hrefs:
                continue  # deduplica por href, não por texto do link
            seen_hrefs.add(h)
            name = text or h
            pages.setdefault(name, h)
        return pages

    def logout(self):
        self.clear_cache()
        if self.profile.logout_url:
            try:
                self._open(self.profile.logout_url)
            except ModemError as e:
                logger.debug("Logout ignorado (%s): %s", self.host, e)

    def submit(self, page, form, values):
        self.clear_cache()
        action = urllib.parse.urljoin(urllib.parse.urljoin(self.base, page), form.action or page)
        if form.method == "post":
            return self._open(action, values)
        qs = _urlencode(values).decode("ascii")
        sep = "&" if "?" in action else "?"
        return self._open(action + sep + qs)

    # ---- bloqueio de aparelho / Wi-Fi ligado-desligado / reinício ----
    # É o que a janela de aparelhos e o agendador usam. O padrão é dizer
    # que não há suporte; cada driver pode sobrescrever (ex.: Intelbras
    # implementa set_wifi_enabled com a API). O caminho genérico (HTML)
    # só age quando encontra a página e o campo certos no modem — sem
    # eles, levanta ModemError e não envia nada.

    def _find_page(self, keywords):
        """(nome, url) da primeira página cujo nome ou endereço contenha
        alguma das palavras-chave, ou None."""
        for name, url in (self.pages or {}).items():
            hay = f"{name} {url}".lower()
            if any(k in hay for k in keywords):
                return name, url
        return None

    @staticmethod
    def _field(form, kinds, *name_words):
        """Primeiro campo do formulário com o tipo e o nome certos."""
        for f in form.fields:
            if kinds and f.kind not in kinds:
                continue
            if any(w in f.name.lower() for w in name_words):
                return f
        return None

    @staticmethod
    def _form_defaults(form):
        """Valores atuais de um formulário (o que o usuário enviaria sem
        mudar nada): ocultos, caixas marcadas, rádio marcado, demais
        campos com o valor atual."""
        values = {}
        for f in form.fields:
            if f.kind == "hidden":
                values[f.name] = f.value
            elif f.kind == "checkbox":
                if f.checked:
                    values[f.name] = f.value or "on"
            elif f.kind == "radio":
                if f.checked:
                    values[f.name] = f.value
            elif f.kind in ("text", "email", "select", "textarea", "number"):
                values[f.name] = f.value
        return values

    def _enable_value(self, form, field, on):
        """Valor para um campo de ligar/desligar.

        Checkbox: marcado (valor ou "on") para ligar, ausente para
        desligar. Select/rádio: a opção que fala de ligado/desligado.
        Sem opção correspondente, levanta ModemError.
        """
        if field.kind == "checkbox":
            return {field.name: field.value or "on"} if on else {}
        if field.kind == "select":
            options = field.options
        else:  # rádio: as opções são os campos com o mesmo nome
            options = [(f.value, f.value) for f in form.fields
                       if f.name == field.name and f.kind == "radio"]
        want_on = ("enable", "on", "ativar", "ligado", "ativo", "1", "true", "sim")
        want_off = ("disable", "off", "desativar", "desligado", "inativo", "0", "false", "não", "nao")
        want = want_on if on else want_off
        for value, text in options:
            if any(w in f"{value} {text}".lower() for w in want):
                return {field.name: value}
        raise ModemError("Não encontrei a opção de ligar/desligar neste modem.")

    def block_device(self, mac):
        """Bloqueia um aparelho pelo endereço MAC.

        Caminho genérico: procura a página de filtro MAC / controle de
        acesso, carrega, acha o formulário com o campo de MAC e envia.
        Sem a página ou sem o campo, levanta ModemError e não envia nada.
        """
        mac = _normalize_mac(mac)
        found = self._find_page(("mac", "filter", "filtro", "access",
                                 "controle de acesso", "bloqueio", "block", "acl"))
        if not found:
            raise ModemError("Este modem não tem bloqueio de aparelho pelo programa.")
        _name, page = found
        html = self.get(page)
        for form in parse_forms(html):
            mac_field = self._field(form, ("text", "email"), "mac")
            if mac_field is None:
                continue
            values = self._form_defaults(form)
            values[mac_field.name] = mac
            act = self._field(form, ("checkbox", "select", "radio"),
                              "enable", "enabled", "ativar", "add", "adicionar",
                              "block", "bloquear")
            if act is not None:
                values.pop(act.name, None)
                try:
                    values.update(self._enable_value(form, act, True))
                except ModemError:
                    pass  # campo de ação sem opção clara: envia só o MAC
            self.submit(page, form, values)
            logger.info("Bloqueio de %s enviado ao modem %s.", mac, self.host)
            return True
        raise ModemError("Não encontrei o campo de endereço MAC na página de "
                         "filtro deste modem. O bloqueio precisa ser feito "
                         "na página do modem.")

    def unblock_device(self, mac):
        """Desbloqueia um aparelho.

        Não há um caminho genérico seguro: desbloquear costuma ser
        selecionar o aparelho numa lista e apertar "Excluir", e cada
        modem faz isso de um jeito. Por isso o desbloqueio pelo programa
        não é tentado — remova o aparelho na página de filtro MAC do modem.
        Drivers que souberem o comando certo podem sobrescrever.
        """
        _normalize_mac(mac)
        raise ModemError("Não foi possível desbloquear pelo programa: remova o "
                         "aparelho na página de filtro MAC do modem.")

    def set_wifi_enabled(self, enabled):
        """Liga (True) ou desliga (False) o Wi-Fi.

        Caminho genérico: procura a página do Wi-Fi e o campo de
        ligar/desligar e envia em todos os formulários que tiverem esse
        campo (ex.: um por banda, 2,4 GHz e 5 GHz). Sem página ou sem
        campo, levanta ModemError e não faz nada.
        """
        found = self._find_page(("wifi", "wi-fi", "wireless", "rede sem fio"))
        if not found:
            raise ModemError("Este modem não tem ligar/desligar o Wi-Fi pelo programa.")
        _name, page = found
        html = self.get(page)
        done = 0
        for form in parse_forms(html):
            field = self._field(form, ("checkbox", "select", "radio"),
                                "enable", "enabled", "ativar", "radio", "wifi")
            if field is None:
                continue
            values = self._form_defaults(form)
            values.pop(field.name, None)
            try:
                values.update(self._enable_value(form, field, enabled))
            except ModemError:
                continue  # campo com o nome certo mas sem opção de ligar/desligar
            self.submit(page, form, values)
            done += 1
        if not done:
            raise ModemError("Não encontrei o campo de ligar/desligar o Wi-Fi "
                             "na página deste modem.")
        logger.info("Wi-Fi %s no modem %s.", "ligado" if enabled else "desligado", self.host)
        return True

    def reboot(self):
        """Reinicia o modem. O padrão é não ter suporte: só drivers que
        sabem o comando certo (ex.: Intelbras, actionID 1) reiniciam.
        O caminho genérico não tenta adivinhar o formulário da página
        de reinício — enviar o formulário errado poderia restaurar o
        modem de fábrica."""
        raise ModemError("Este modem não tem reinício pelo programa.")


def make_modem(host, profile):
    """Cria o driver certo para o perfil (via drivers/registry.py).

    O nome do driver vem de profile.driver; vazio significa decidir pelo
    login_kind (para compatibilidade com JSONs antigos): "intelbras"
    usa o driver Intelbras, qualquer outro usa o genérico (HTML).
    Driver desconhecido cai no genérico, nunca quebra o programa.
    """
    name = getattr(profile, "driver", "") or (
        "intelbras" if profile.login_kind == "intelbras" else "generic")
    try:
        from drivers import get_driver

        cls = get_driver(name) or Modem
    except ImportError:
        # Sem o pacote drivers (não deveria acontecer): comportamento antigo.
        if name == "intelbras":
            from intelbras import IntelbrasModem

            return IntelbrasModem(host, profile)
        cls = Modem
    return cls(host, profile)


def candidate_hosts():
    """Endereços onde o modem pode estar, em ordem de probabilidade.

    Primeiro o gateway da rede em que o PC está (o .1 da rede local,
    que quase sempre é o modem), depois os endereços usados pelos
    modems mais comuns. Sem duplicatas.
    """
    from netscan import local_ip
    gw = local_ip().rsplit(".", 1)[0] + ".1"  # roteador da rede em que o PC está
    extra = ["192.168.0.254", "192.168.1.254", "192.168.254.254"]
    hosts = [gw]
    for h in list(COMMON_HOSTS) + extra:
        if h not in hosts:
            hosts.append(h)
    return hosts


def _match_profile(html, headers, profiles):
    """Devolve (perfil, como) para a página inicial de um modem.

    como é "assinatura" (o texto do perfil apareceu na página),
    "fingerprint" (o driver foi reconhecido) ou None.

    Ordem: fingerprint primeiro, assinatura do perfil depois. O
    fingerprint desempata modelos da mesma marca pelo número do modelo
    (ver drivers/registry.py), e a assinatura do perfil é só o texto
    da marca — por isso ela erra nesses casos: a página do Intelbras
    ACtion RF 1200 contém "intelbras" e casaria com o GF1200 (API)
    antes de chegar ao ACtion, embora o ACtion use painel HTML.
    O Vivo (sem driver próprio) continua caindo na assinatura, pois o
    fingerprint não o reconhece.
    """
    try:
        from drivers import fingerprint
    except ImportError:
        fingerprint = None
    if fingerprint is not None and html:
        driver_name = fingerprint(html, headers)
        if driver_name:
            for prof in profiles:
                prof_driver = getattr(prof, "driver", "") or (
                    "intelbras" if prof.login_kind == "intelbras" else "generic")
                if prof_driver == driver_name:
                    return prof, "fingerprint"
    for prof in profiles:
        if prof.signature and prof.signature.lower() in html.lower():
            return prof, "assinatura"
    return None, None


def find_modems(profiles, hosts=None, timeout=3, progress=None, stop=None):
    """Procura modems na rede. Retorna lista de dicts, os mais certos primeiro.

    Cada item tem: host, profile, how ("assinatura", "fingerprint" ou
    "respondeu"). Hosts que respondem mas não batem com nenhum perfil
    entram no fim da lista com o perfil genérico — o usuário ainda
    pode escolher um deles. Hosts que não respondem ficam de fora.

    A varredura é paralela (até 8 ao mesmo tempo) para não demorar:
    com timeout de 3 s, 10 endereços levam ~3-4 s, não 30 s.
    progress(i, n) é chamado a cada endereço checado; stop é um
    threading.Event opcional para interromper.
    """
    if hosts is None:
        hosts = candidate_hosts()
    done = [0]

    def job(host):
        if stop is not None and stop.is_set():
            return None
        try:
            modem = Modem(host, timeout=timeout)
            html = modem.identify()
            headers = getattr(modem, "last_headers", {}) or {}
        except ModemError as e:
            logger.debug("Detecção: %s não respondeu (%s)", host, e)
            return None
        finally:
            done[0] += 1
            if progress:
                progress(done[0], len(hosts))
        prof, how = _match_profile(html, headers, profiles)
        if prof is None:
            return {"host": host, "profile": GENERIC, "how": "respondeu"}
        return {"host": host, "profile": prof, "how": how}

    with ThreadPoolExecutor(8) as ex:
        found = [r for r in ex.map(job, hosts) if r is not None]
    # Primeiro os identificados (assinatura/fingerprint), depois os que
    # só responderam; dentro de cada grupo, vale a ordem dos candidatos.
    order = {h: i for i, h in enumerate(hosts)}
    found.sort(key=lambda r: (0 if r["how"] != "respondeu" else 1, order[r["host"]]))
    return found


def detect(profiles, hosts=None, timeout=3):
    """Procura o modem na rede. Retorna (host, perfil) ou None.

    Atalho para find_modems(): o primeiro resultado, que é o mais
    certo (assinatura/fingerprint antes de quem só respondeu).
    """
    found = find_modems(profiles, hosts=hosts, timeout=timeout)
    if not found:
        return None
    first = found[0]
    return first["host"], first["profile"]
