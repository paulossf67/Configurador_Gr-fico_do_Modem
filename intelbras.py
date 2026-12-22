"""Driver para roteadores Intelbras com interface web em /api/v1 (ex.: GF1200).

Baseado no JavaScript da própria interface do roteador:
  login   POST /api/v1/session  {username, password} (embaralhados) -> {token}
  ler     GET  /api/v1/<recurso>            (Authorization: Bearer <token>)
  gravar  PUT  /api/v1/wireless/<id>        (corpo completo, senha embaralhada)
  aplicar POST /api/v1/action {actionID: 5}
  reiniciar POST /api/v1/action {actionID: 1}
"""
import json
import logging
import urllib.error
import urllib.request

import intelbras_auth as auth
from drivers.base import RouterDriver
from modem import AuthError, LockedError, ModemError, NetworkError, SessionExpired

logger = logging.getLogger(__name__)


def _first(obj):
    """Primeiro item de uma lista, ou o próprio dict. Lista vazia/ausente vira {}."""
    if isinstance(obj, dict):
        return obj
    if isinstance(obj, (list, tuple)) and obj and isinstance(obj[0], dict):
        return obj[0]
    return {}


def _as_list(obj):
    """Lista, dict (vira [dict]) ou None (vira []). Itens que não são dict são ignorados."""
    if obj is None:
        return []
    if isinstance(obj, dict):
        return [obj]
    if isinstance(obj, (list, tuple)):
        return [item for item in obj if isinstance(item, dict)]
    return []


class IntelbrasModem(RouterDriver):
    custom = True  # o app usa telas próprias em vez de formulários genéricos
    SIGNATURES = ["intelbras"]

    def __init__(self, host, profile, timeout=10):
        self.host, self.profile, self.timeout = host, profile, timeout
        # Respeita o scheme do perfil; "auto" começa com https (a API
        # também pode exigir https) e _call cai para http se falhar.
        self.scheme = getattr(profile, "scheme", "http") or "http"
        if self.scheme not in ("http", "https", "auto"):
            self.scheme = "http"
        self._https_fallback_done = False
        if self.scheme in ("https", "auto"):
            self.base = f"https://{host}/api/v1/"
            # Mesmo motivo que em modem.Modem: certificado autoassinado
            # de aparelho na rede local, nunca de servidor na internet.
            import ssl

            self._ssl_context = ssl._create_unverified_context()
        else:
            self.base = f"http://{host}/api/v1/"
            self._ssl_context = None
        self.last_headers = {}
        self.token = None
        self.pages = {"Wi-Fi": "wifi", "Aparelhos conectados": "devices",
                      "Informações": "info", "Reinício diário": "daily", "Reiniciar": "reboot"}

    # ---- baixo nível ----
    def _call(self, path, method="GET", data=None):
        headers = {"Content-Type": "application/json", "Cache-Control": "no-cache"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(self.base + path, body, headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout,
                                        context=self._ssl_context) as r:
                if r.headers:
                    self.last_headers = dict(r.headers)
                raw = r.read().decode("utf-8", "replace")
                return r.status, (json.loads(raw) if raw.strip() else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw
        except (urllib.error.URLError, OSError) as e:
            # scheme "auto": tenta http uma vez se o https falhar.
            if (self.scheme == "auto" and not self._https_fallback_done
                    and self.base.startswith("https://")):
                self._https_fallback_done = True
                self.base = self.base.replace("https://", "http://", 1)
                self._ssl_context = None
                logger.info("Intelbras %s sem https; tentando http.", self.host)
                return self._call(path, method, data)
            raise NetworkError(f"Não foi possível falar com o modem: {getattr(e, 'reason', e)}") from e

    # ---- sessão ----
    def login(self, user, password):
        st, body = self._call("session", "POST", {"username": auth.encode(user),
                                                  "password": auth.encode(password)})
        if st == 200 and isinstance(body, dict) and body.get("token"):
            self.token = body["token"]
            return True
        if not isinstance(body, dict):
            logger.warning("Login Intelbras: resposta inesperada (status %s, corpo não é dict).", st)
            raise AuthError("Usuário ou senha inválidos.")
        code = body.get("code")
        msg = body.get("message")
        if code == "max_attempts":
            logger.warning("Login Intelbras recusado: muitas tentativas.")
            try:
                wait = int(str(msg).strip())
            except ValueError:
                wait = 0
            raise LockedError(f"Muitas tentativas. Aguarde {msg} segundos.", wait)
        if code == "attempts_left":
            logger.warning("Login Intelbras recusado: tentativas restantes: %s.", msg)
            raise AuthError(f"Usuário ou senha inválidos. Tentativas restantes: {msg}.")
        logger.warning("Login Intelbras recusado (status %s, código %s).", st, code)
        raise AuthError("Usuário ou senha inválidos.")

    def logout(self):
        if self.token:
            try:
                self._call("session", "DELETE")
            except ModemError:
                pass
            self.token = None

    def _get(self, resource):
        st, body = self._call(resource)
        if st == 401:
            raise SessionExpired()
        if st != 200:
            raise ModemError(f"O modem respondeu com erro {st}.")
        return body

    # ---- leitura ----
    def info(self):
        dev = _first(self._get("device"))
        st = _first(self._get("status"))
        return {"Modelo": dev.get("model"), "Nome do aparelho": dev.get("alias"),
                "Versão do firmware": dev.get("fw_version"),
                "Ligado há (segundos)": dev.get("uptime"),
                "Internet": "conectada" if st.get("has_internet") else "sem internet",
                "Cabo WAN": "conectado" if st.get("wan_cable") else "desconectado"}

    def wifi(self):
        radios = {}
        for r in _as_list(self._get("radio")):
            rid = r.get("id")
            if rid is not None:
                radios[rid] = r
        nets = []
        for w in _as_list(self._get("wireless")):
            w = dict(w)
            try:
                w["key_plain"] = auth.decode(w.get("key", "") or "")
            except (ValueError, IndexError):
                w["key_plain"] = ""
            radio = radios.get(w.get("radioID")) or {}
            band = radio.get("frequency")
            w["banda"] = {0: "2,4 GHz", 1: "5 GHz"}.get(band, str(w.get("radioID", "")))
            nets.append(w)
        return sorted(nets, key=lambda n: str(n.get("banda", "")))

    def devices(self):
        return _as_list(self._get("connected_device"))

    # ---- escrita ----
    def set_wifi(self, net, ssid=None, password=None, broadcast=None, enabled=None):
        """Grava uma rede. 'net' é um item de wifi(). Depois é preciso chamar apply().

        A senha nunca é apagada por acidente: se password for None e a senha
        original não pôde ser decodificada (key_plain vazio), o 'key' original
        codificado é mantido como está.
        """
        if not isinstance(net, dict) or net.get("id") is None:
            logger.warning("set_wifi chamado sem identificador de rede.")
            raise ModemError("Rede sem identificador (id).")
        body = {k: v for k, v in net.items() if k not in ("key_plain", "banda")}
        if ssid is not None:
            body["ssid"] = ssid
        if broadcast is not None:
            body["broadcast"] = broadcast
        if enabled is not None:
            body["enabled"] = enabled
        if password is not None:
            body["key"] = auth.encode(password)
        elif net.get("key_plain"):
            body["key"] = auth.encode(net.get("key_plain"))
        elif net.get("key"):
            body["key"] = net.get("key")  # decode falhou: mantém o valor original
        else:
            body["key"] = auth.encode("")  # rede aberta, sem senha conhecida
        st, resp = self._call(f"wireless/{net['id']}", "PUT", body)
        if st != 200:
            logger.warning("Modem recusou alteração de Wi-Fi (status %s): %s", st, resp)
            raise ModemError(f"O modem recusou a alteração ({st}): {resp}")

    def set_wifi_enabled(self, enabled):
        """Liga/desliga todas as redes Wi-Fi (usa set_wifi(enabled=) + apply()).

        A senha é mantida: set_wifi com password=None reusa o 'key'
        original codificado, nunca apaga a senha por acidente.
        Bloqueio de aparelho NÃO tem suporte: a API /api/v1, pelo que
        está neste código, não tem nenhum recurso de bloqueio — por isso
        block_device/unblock_device continuam com o erro padrão de Modem.
        """
        nets = self.wifi()
        if not nets:
            raise ModemError("Não encontrei nenhuma rede Wi-Fi neste modem.")
        for net in nets:
            self.set_wifi(net, enabled=bool(enabled))
        self.apply()
        logger.info("Wi-Fi Intelbras %s.", "ligado" if enabled else "desligado")
        return True

    def apply(self):
        try:
            st, resp = self._call("action", "POST", {"actionID": 5})
        except ModemError as e:
            # O Wi-Fi pode cair ao aplicar; a queda de conexão é esperada.
            # Qualquer outro erro (401, recusa do modem etc.) deve aparecer.
            if "Não foi possível falar com o modem" in str(e):
                logger.warning("apply(): conexão caiu ao aplicar (esperado); seguindo.")
                return
            logger.warning("apply() falhou: %s", e)
            raise
        if st != 200:
            logger.warning("Não foi possível aplicar (status %s): %s", st, resp)
            raise ModemError(f"Não foi possível aplicar ({st}): {resp}")

    def daily_reboot(self):
        return _first(self._get("daily_reboot"))

    def set_daily_reboot(self, enable, hour, minute):
        try:
            hour = int(hour)
            minute = int(minute)
        except (TypeError, ValueError):
            logger.warning("set_daily_reboot com horário inválido: %r:%r.", hour, minute)
            raise ModemError("Horário inválido: use hora de 0 a 23 e minuto de 0 a 59.") from None
        if not 0 <= hour <= 23:
            raise ModemError("Hora inválida: use um valor de 0 a 23.")
        if not 0 <= minute <= 59:
            raise ModemError("Minuto inválido: use um valor de 0 a 59.")
        cur = self.daily_reboot()
        body = {**cur, "enable": bool(enable), "hour": hour, "minute": minute}
        rid = cur.get("id", 0)
        st, resp = self._call(f"daily_reboot/{rid}", "PUT", body)
        if st != 200:
            logger.warning("Modem recusou reinício diário (status %s): %s", st, resp)
            raise ModemError(f"O modem recusou a alteração ({st}): {resp}")
        self.apply()

    def reboot(self):
        st, resp = self._call("action", "POST", {"actionID": 1})
        if st != 200:
            logger.warning("Modem recusou reinício (status %s): %s", st, resp)
            raise ModemError(f"Não foi possível reiniciar ({st}): {resp}")


try:
    # Registra o driver no registry (drivers/registry.py). É o que vale
    # quando intelbras.py é importado antes do pacote drivers terminar
    # de carregar (o import em drivers/__init__.py pode falhar por ciclo
    # nesse caso, e este registro cobre essa ordem de importação).
    from drivers.registry import register

    register("intelbras", IntelbrasModem)
except Exception:  # noqa: BLE001
    pass
