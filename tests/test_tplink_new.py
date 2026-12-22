"""Testes do driver do TP-Link Archer NOVO (login criptografado, v1.5.0).

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real nem da biblioteca instalada: ela é simulada
com mock (sys.modules). A API simulada aqui é a confirmada no pacote
tplinkrouterc6u 5.12.2 instalado aqui (get_client, authorize, logout,
get_firmware, get_status, set_wifi(Connection, enable), reboot).
"""
import sys
import types
import unittest
from contextlib import contextmanager
from enum import Enum
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drivers import get_driver  # noqa: E402
from drivers.tplink import TplinkModem  # noqa: E402
from drivers.tplink_new import TplinkNewModem  # noqa: E402
from modem import ModemError  # noqa: E402


class FakeConnection(Enum):
    HOST_2G = "HOST_2G"
    HOST_5G = "HOST_5G"
    HOST_6G = "HOST_6G"
    GUEST_2G = "GUEST_2G"
    GUEST_5G = "GUEST_5G"
    GUEST_6G = "GUEST_6G"
    IOT_2G = "IOT_2G"
    IOT_5G = "IOT_5G"
    IOT_6G = "IOT_6G"
    WIRED = "WIRED"


class FakeDevice:
    def __init__(self, dtype, mac, ip, hostname, signal=-50, active=True):
        self.type = dtype
        self._macaddr, self._ipaddr = mac, ip
        self.hostname, self.signal, self.active = hostname, signal, active

    @property
    def macaddr(self):
        return self._macaddr

    @property
    def ipaddr(self):
        return self._ipaddr


class FakeStatus:
    wifi_2g_enable = True
    wifi_5g_enable = False
    wifi_6g_enable = None  # modelo sem 6 GHz: fica de fora
    guest_2g_enable = True
    guest_5g_enable = None
    guest_6g_enable = None
    iot_2g_enable = None
    iot_5g_enable = None
    iot_6g_enable = None
    devices = [FakeDevice(FakeConnection.HOST_2G, "AA:BB:CC:00:00:01",
                          "192.168.0.2", "celular"),
               FakeDevice(FakeConnection.WIRED, "AA:BB:CC:00:00:02",
                          "192.168.0.3", "pc", signal=None)]


class FakeFirmware:
    model = "Archer AX10 v1.0"
    hardware_version = "Archer AX10 v1.0"
    firmware_version = "1.3.0 Build 20240101"


class FakeIPv4:
    lan_ipv4_ipaddr = "192.168.0.1"
    lan_ipv4_netmask = "255.255.255.0"
    wan_ipv4_gateway = "187.44.1.1"
    wan_ipv4_pridns = "8.8.8.8"
    wan_ipv4_snddns = "8.8.4.4"


class FakeClient:
    calls = []
    authorize_error = None

    def __init__(self, url, password, user):
        self.url, self.password, self.user = url, password, user
        self.authorized = False

    def authorize(self):
        if FakeClient.authorize_error is not None:
            raise FakeClient.authorize_error
        self.authorized = True
        FakeClient.calls.append("authorize")

    def logout(self):
        self.authorized = False
        FakeClient.calls.append("logout")

    def get_firmware(self):
        return FakeFirmware()

    def get_status(self):
        return FakeStatus()

    def get_ipv4_status(self):
        return FakeIPv4()

    def set_wifi(self, conn, enable):
        FakeClient.calls.append(("set_wifi", conn, enable))

    def reboot(self):
        FakeClient.calls.append("reboot")


class FakeProvider:
    last_client = None

    @staticmethod
    def get_client(url, password, username="admin", **kwargs):
        FakeProvider.last_client = FakeClient(url, password, username)
        FakeProvider.last_kwargs = kwargs
        return FakeProvider.last_client


@contextmanager
def fake_lib():
    mod = types.ModuleType("tplinkrouterc6u")
    mod.TplinkRouterProvider = FakeProvider
    mod.Connection = FakeConnection
    with mock.patch.dict(sys.modules, {"tplinkrouterc6u": mod}):
        yield


@contextmanager
def no_lib():
    # Módulo com valor None: `from tplinkrouterc6u import ...` dá ImportError.
    with mock.patch.dict(sys.modules, {"tplinkrouterc6u": None}):
        yield


class TestTplinkNew(unittest.TestCase):
    def setUp(self):
        FakeClient.calls = []
        FakeClient.authorize_error = None
        FakeProvider.last_client = None

    def test_registro(self):
        self.assertIs(get_driver("tplink-new"), TplinkNewModem)
        self.assertIs(get_driver("tplink"), TplinkModem)

    def test_login_sem_biblioteca(self):
        with no_lib():
            with self.assertRaises(ModemError) as ctx:
                TplinkNewModem("192.168.0.1").login("admin", "senha")
        self.assertIn("pip install tplinkrouterc6u", str(ctx.exception))

    def test_login_com_biblioteca(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            self.assertTrue(m.login("admin", "senha"))
            self.assertIsNotNone(m._client)
            self.assertTrue(m._client.authorized)
        self.assertEqual(FakeProvider.last_client.url, "http://192.168.0.1")
        self.assertEqual(FakeProvider.last_client.user, "admin")
        self.assertIn("authorize", FakeClient.calls)

    def test_logout(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            m.login("admin", "senha")
            m.logout()
            self.assertIsNone(m._client)
        self.assertIn("logout", FakeClient.calls)

    def test_wifi(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            m.login("admin", "senha")
            nets = m.wifi()
        by_conn = {n["connection"]: n for n in nets}
        self.assertEqual(by_conn["HOST_2G"]["banda"], "2,4 GHz")
        self.assertTrue(by_conn["HOST_2G"]["enabled"])
        self.assertFalse(by_conn["HOST_5G"]["enabled"])
        self.assertEqual(by_conn["GUEST_2G"]["tipo"], "Visitantes")
        self.assertNotIn("HOST_6G", by_conn)  # sem 6 GHz neste modelo
        # SSID não vem na biblioteca: fica vazio, nunca inventado.
        self.assertEqual(by_conn["HOST_2G"]["ssid"], "")

    def test_set_wifi_liga_desliga(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            m.login("admin", "senha")
            net = m.wifi()[0]
            m.set_wifi(net, enabled=False)
        self.assertIn(("set_wifi", FakeConnection.HOST_2G, False), FakeClient.calls)

    def test_set_wifi_recusa_nome_e_senha(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            m.login("admin", "senha")
            net = m.wifi()[0]
            for kwargs in ({"ssid": "NovoNome"}, {"password": "novasenha123"},
                           {"broadcast": False}):
                with self.assertRaises(ModemError, msg=str(kwargs)):
                    m.set_wifi(net, **kwargs)
        # Nenhuma tentativa chegou a ligar/desligar nada.
        self.assertNotIn("set_wifi", [c[0] if isinstance(c, tuple) else c
                                      for c in FakeClient.calls])

    def test_devices(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            m.login("admin", "senha")
            devs = m.devices()
        self.assertEqual(devs[0]["hostname"], "celular")
        self.assertEqual(devs[0]["ip"], "192.168.0.2")
        self.assertEqual(devs[0]["mac"], "AA:BB:CC:00:00:01")
        self.assertEqual(devs[0]["network"], "HOST_2G")
        self.assertEqual(devs[1]["network"], "WIRED")

    def test_info(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            m.login("admin", "senha")
            info = m.info()
        self.assertEqual(info["Modelo"], "Archer AX10 v1.0")
        self.assertIn("1.3.0", info["Versão do firmware"])
        self.assertEqual(info["IP da LAN"], "192.168.0.1")

    def test_reboot(self):
        with fake_lib():
            m = TplinkNewModem("192.168.0.1")
            m.login("admin", "senha")
            m.reboot()
        self.assertIn("reboot", FakeClient.calls)

    def test_login_web_encrypted_password(self):
        FakeClient.authorize_error = Exception(
            "You need to use web encrypted password instead. Check the documentation!")
        with fake_lib():
            with self.assertRaises(ModemError) as ctx:
                TplinkNewModem("192.168.0.1").login("admin", "senha")
        self.assertIn("web encrypted password", str(ctx.exception))
        self.assertIn("F12", str(ctx.exception))


class TestDelegacao(unittest.TestCase):
    NEW_PAGE = "<html>tplinkwifi <script src='/cgi/login'></script></html>"

    def test_delega_para_o_driver_novo(self):
        with fake_lib():
            m = TplinkModem("192.168.0.1")
            with mock.patch.object(TplinkModem, "get", return_value=self.NEW_PAGE):
                self.assertTrue(m.login("admin", "senha"))
            # A instância virou o driver novo (o app guarda esta instância).
            self.assertIsInstance(m, TplinkNewModem)
            self.assertTrue(m._client.authorized)
            self.assertTrue(m.custom)

    def test_delegacao_sem_biblioteca_mantem_erro_claro(self):
        with no_lib():
            m = TplinkModem("192.168.0.1")
            with mock.patch.object(TplinkModem, "get", return_value=self.NEW_PAGE):
                with self.assertRaises(ModemError) as ctx:
                    m.login("admin", "senha")
        self.assertIn("pip install tplinkrouterc6u", str(ctx.exception))
        self.assertIsInstance(m, TplinkModem)  # não virou driver novo


if __name__ == "__main__":
    unittest.main()
