"""Driver para o TP-Link Archer NOVO (interface em JavaScript, login criptografado).

Usa a biblioteca tplinkrouterc6u (PyPI, versão 5.12.2, confirmada em
22/12/2026 no código instalado, não só no README):

    pip install tplinkrouterc6u

Ela traz requests, pycryptodome e macaddress. É dependência OPCIONAL:
sem ela instalada, login() explica como instalar em vez de quebrar.

O que a biblioteca oferece (confirmado por introspecção do pacote 5.12.2):
    TplinkRouterProvider.get_client(url, senha, usuário) -> cliente
        usuário padrão "admin" (alguns modelos usam "user")
    authorize() / logout()
        só 1 usuário pode estar logado por vez — sempre logout no fim
    get_firmware() -> modelo, versão do hardware, versão do firmware
    get_status()   -> Wi-Fi ligado/desligado por banda + aparelhos conectados
    set_wifi(Connection, enable) -> liga/desliga uma rede (só isso!)
    get_ipv4_status() -> WAN/LAN, gateway, DNS, máscara
    reboot()

O que ela NÃO oferece (limite honesto, não é falta de código aqui): ler
ou trocar o nome (SSID) e a senha do Wi-Fi. O Status não traz o SSID, e
set_wifi só liga/desliga. Por isso wifi() devolve as redes sem SSID, e
set_wifi() com ssid/senha recusa com mensagem clara em vez de fingir
que gravou. Para trocar nome/senha no Archer novo, use a página do
modem no navegador.

Alguns modelos (ex.: C5400X) pedem a "web encrypted password" em vez
da senha normal: é o valor do campo de senha depois de digitado, copiado
no console do navegador (F12). O login() detecta esse caso e explica.
"""
import logging

from drivers.base import RouterDriver
from modem import ModemError

logger = logging.getLogger(__name__)

_PIP_MSG = ("Para o Archer novo, instale a dependência com: "
            "pip install tplinkrouterc6u  (ou rode o Iniciar.bat novamente).")

# (nome no enum Connection, rótulo da banda, atributo no Status, tipo)
_BANDS = (
    ("HOST_2G", "2,4 GHz", "wifi_2g_enable", "Principal"),
    ("HOST_5G", "5 GHz", "wifi_5g_enable", "Principal"),
    ("HOST_6G", "6 GHz", "wifi_6g_enable", "Principal"),
    ("GUEST_2G", "2,4 GHz", "guest_2g_enable", "Visitantes"),
    ("GUEST_5G", "5 GHz", "guest_5g_enable", "Visitantes"),
    ("GUEST_6G", "6 GHz", "guest_6g_enable", "Visitantes"),
    ("IOT_2G", "2,4 GHz", "iot_2g_enable", "IoT"),
    ("IOT_5G", "5 GHz", "iot_5g_enable", "IoT"),
    ("IOT_6G", "6 GHz", "iot_6g_enable", "IoT"),
)


def _str(obj, *names):
    """Primeiro atributo não vazio (a biblioteca guarda alguns com _)."""
    for name in names:
        value = getattr(obj, name, None)
        if value:
            return str(value)
    return ""


class TplinkNewModem(RouterDriver):
    """Archer novo (API criptografada). Telas próprias, como o Intelbras."""

    DRIVER_NAME = "tplink-new"
    SIGNATURES = ["TP-LINK", "tplinkwifi", "Archer", "tplink"]
    custom = True

    def __init__(self, host="192.168.0.1", profile=None, timeout=10):
        self.host, self.profile, self.timeout = host, profile, timeout
        self.scheme = getattr(profile, "scheme", "http") or "http"
        if self.scheme not in ("http", "https", "auto"):
            self.scheme = "http"
        self.base = f"{self.scheme}://{host}/" if self.scheme != "auto" else f"https://{host}/"
        self._api_url = self.base.rstrip("/")
        self.last_headers = {}
        self.last_challenge = ""
        self._client = None
        self._connection = None
        self.pages = {"Wi-Fi": "wifi", "Aparelhos conectados": "devices",
                      "Informações": "info", "Reiniciar": "reboot"}

    # ---- biblioteca (opcional) ----
    @staticmethod
    def _load_library():
        try:
            from tplinkrouterc6u import Connection, TplinkRouterProvider
        except ImportError:
            raise ModemError(_PIP_MSG) from None
        return Connection, TplinkRouterProvider

    def _urls(self):
        if self.scheme == "auto":
            return [f"https://{self.host}", f"http://{self.host}"]
        return [self._api_url]

    # ---- sessão ----
    def login(self, user, password):
        Connection, Provider = self._load_library()
        self._connection = Connection
        last_error = None
        for url in self._urls():
            try:
                # verify_ssl=False: o certificado do modem é autoassinado,
                # como em modem.Modem — só vale para aparelho na rede local.
                client = Provider.get_client(url, password, user,
                                             verify_ssl=False, timeout=self.timeout)
                client.authorize()
            except Exception as e:  # noqa: BLE001
                last_error = e
                if "web encrypted" in str(e).lower():
                    raise ModemError(
                        "Este Archer pede a 'web encrypted password' em vez da "
                        "senha normal. Para pegá-la: abra a página do modem no "
                        "navegador, digite a senha, clique fora do campo, aperte "
                        "F12 > Console e digite document.getElementById("
                        "\"login-password\").value; — use o valor que aparecer "
                        "como senha aqui.") from e
                logger.debug("Login TP-Link novo falhou em %s: %s", url, e)
                continue
            self._client = client
            self._api_url = url
            self.base = url + "/"
            return True
        raise ModemError(
            f"Não foi possível entrar no Archer ({last_error}). Confira o IP, "
            "o usuário e a senha.") from last_error

    def logout(self):
        if self._client is not None:
            try:
                self._client.logout()
            except Exception:  # noqa: BLE001
                pass
            self._client = None

    def _require(self):
        if self._client is None:
            raise ModemError("Conecte-se primeiro ao modem.")
        return self._client

    def _call(self, func, *args):
        try:
            return func(*args)
        except ModemError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ModemError(f"O modem respondeu com erro: {e}") from e

    # ---- leitura ----
    def info(self):
        client = self._require()
        fw = self._call(client.get_firmware)
        try:
            v4 = client.get_ipv4_status()
        except Exception as e:  # noqa: BLE001
            logger.debug("get_ipv4_status falhou (%s); info sem dados de rede.", e)
            v4 = None
        data = {"Modelo": getattr(fw, "model", None),
                "Versão do hardware": getattr(fw, "hardware_version", None),
                "Versão do firmware": getattr(fw, "firmware_version", None)}
        if v4 is not None:
            data.update({
                "IP da LAN": getattr(v4, "lan_ipv4_ipaddr", None),
                "Máscara da LAN": getattr(v4, "lan_ipv4_netmask", None),
                "Gateway WAN": getattr(v4, "wan_ipv4_gateway", None),
                "DNS primário": getattr(v4, "wan_ipv4_pridns", None),
                "DNS secundário": getattr(v4, "wan_ipv4_snddns", None),
            })
        return data

    def wifi(self):
        """Redes Wi-Fi: banda, tipo e ligada/desligada.

        O SSID e a senha NÃO vêm na biblioteca (o Status não os traz),
        por isso ssid/key_plain ficam vazios — não é dado perdido, é
        dado que a API não devolve. Bandas sem suporte no modelo
        (valor None no Status) ficam de fora.
        """
        client = self._require()
        status = self._call(client.get_status)
        nets = []
        for conn_name, banda, attr, tipo in _BANDS:
            enabled = getattr(status, attr, None)
            if enabled is None:
                continue
            nets.append({"ssid": "", "key_plain": "", "banda": banda, "tipo": tipo,
                         "enabled": bool(enabled), "broadcast": True, "security": "",
                         "connection": conn_name})
        return nets

    def devices(self):
        client = self._require()
        status = self._call(client.get_status)
        out = []
        for d in getattr(status, "devices", None) or []:
            dtype = getattr(d, "type", None)
            out.append({"hostname": getattr(d, "hostname", "") or "",
                        "ip": _str(d, "ipaddr", "_ipaddr"),
                        "mac": _str(d, "macaddr", "_macaddr"),
                        "network": getattr(dtype, "name", str(dtype)) if dtype else "",
                        "signalLevel": getattr(d, "signal", None),
                        "active": bool(getattr(d, "active", True))})
        return out

    # ---- escrita ----
    def set_wifi(self, net, ssid=None, password=None, broadcast=None, enabled=None):
        """Só liga/desliga a rede. Nome, senha e visibilidade NÃO têm
        suporte na biblioteca — recusar é melhor que fingir que gravou.
        """
        if ssid is not None or password is not None:
            raise ModemError(
                "A biblioteca do Archer novo não permite trocar o nome nem "
                "a senha do Wi-Fi, só ligar e desligar a rede. Para trocar "
                "nome/senha, use a página do modem no navegador.")
        if broadcast is not None:
            raise ModemError(
                "Ocultar o nome da rede não tem suporte no Archer novo.")
        if enabled is None:
            raise ModemError("Nada a alterar: informe se a rede fica ligada ou não.")
        if not isinstance(net, dict) or not net.get("connection"):
            raise ModemError("Rede sem identificador (connection).")
        Connection = self._connection or self._load_library()[0]
        try:
            conn = Connection[net["connection"]]
        except KeyError:
            raise ModemError(f"Rede desconhecida: {net['connection']}.") from None
        client = self._require()
        self._call(client.set_wifi, conn, bool(enabled))

    def apply(self):
        """No Archer novo o set_wifi já aplica na hora; não há passo extra."""
        return None

    def daily_reboot(self):
        raise ModemError("Reinício diário não suportado neste modelo.")

    def reboot(self):
        client = self._require()
        self._call(client.reboot)


try:
    from drivers.registry import register

    register("tplink-new", TplinkNewModem)
except Exception:  # noqa: BLE001
    pass
