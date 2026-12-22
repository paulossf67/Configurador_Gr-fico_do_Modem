"""Testes do alerta de aparelho novo (device_alerts.py)."""
import threading
import time
import unittest

from device_alerts import (
    DEFAULT_INTERVAL_MINUTES,
    DeviceWatcher,
    beep,
    find_new_devices,
    normalize_mac,
)


def _dev(mac, ip="192.168.0.10", nome="Celular"):
    return {"mac": mac, "ip": ip, "nome": nome}


class TestNormalizeMac(unittest.TestCase):
    def test_maiusculas_e_hifen(self):
        self.assertEqual(normalize_mac("aa-bb-cc-dd-ee-ff"),
                         "AA:BB:CC:DD:EE:FF")
        self.assertEqual(normalize_mac("aa:bb:cc:dd:ee:ff"),
                         "AA:BB:CC:DD:EE:FF")

    def test_invalido_vira_vazio(self):
        self.assertEqual(normalize_mac(""), "")
        self.assertEqual(normalize_mac(None), "")
        self.assertEqual(normalize_mac("não-é-um-mac"), "")
        self.assertEqual(normalize_mac("AA:BB:CC:DD:EE"), "")


class TestFindNewDevices(unittest.TestCase):
    def test_conhecidos_fora_novos_dentro(self):
        known = {"AA:BB:CC:DD:EE:01"}
        scanned = [_dev("AA:BB:CC:DD:EE:01", nome="Meu PC"),
                   _dev("AA:BB:CC:DD:EE:02", nome="TV")]
        novos = find_new_devices(known, scanned)
        self.assertEqual([d["mac"] for d in novos], ["AA:BB:CC:DD:EE:02"])
        self.assertEqual(novos[0]["nome"], "TV")

    def test_mac_vazio_ignorado(self):
        scanned = [_dev(""), _dev("AA:BB:CC:DD:EE:03")]
        self.assertEqual(len(find_new_devices(set(), scanned)), 1)

    def test_gateway_ignorado(self):
        scanned = [_dev("AA:BB:CC:DD:EE:01", nome="Modem"),
                   _dev("AA:BB:CC:DD:EE:02", nome="TV")]
        novos = find_new_devices(set(), scanned,
                                 gateway_mac="aa-bb-cc-dd-ee-01")
        self.assertEqual([d["mac"] for d in novos], ["AA:BB:CC:DD:EE:02"])

    def test_normalizacao_na_comparacao(self):
        known = {"aa-bb-cc-dd-ee-01"}  # minúsculas e "-" no conhecido
        scanned = [_dev("AA:BB:CC:DD:EE:01")]
        self.assertEqual(find_new_devices(known, scanned), [])

    def test_duplicado_no_scan_uma_vez_so(self):
        scanned = [_dev("AA:BB:CC:DD:EE:02"), _dev("AA:BB:CC:DD:EE:02")]
        self.assertEqual(len(find_new_devices(set(), scanned)), 1)

    def test_aceita_tupla_do_scan(self):
        scanned = [("192.168.0.10", "AA:BB:CC:DD:EE:02", "TV")]
        novos = find_new_devices(set(), scanned)
        self.assertEqual(novos, [{"mac": "AA:BB:CC:DD:EE:02",
                                  "ip": "192.168.0.10", "nome": "TV"}])

    def test_vazio(self):
        self.assertEqual(find_new_devices(set(), []), [])
        self.assertEqual(find_new_devices(None, None), [])


class TestBeep(unittest.TestCase):
    def test_nao_explode_sem_winsound(self):
        # No Linux não há winsound: o beep não faz nada e não levanta erro.
        beep()


class TestDeviceWatcher(unittest.TestCase):
    def _wait(self, event, timeout=3.0):
        self.assertTrue(event.wait(timeout), "o vigia não chamou on_new")

    def test_avisa_aparelho_novo_na_segunda_varredura(self):
        calls = {"n": 0}
        got = []
        done = threading.Event()

        def scan_fn():
            calls["n"] += 1
            if calls["n"] < 2:
                return []
            return [_dev("AA:BB:CC:DD:EE:02", nome="TV da sala")]

        def on_new(new):
            got.extend(new)
            done.set()

        watcher = DeviceWatcher(scan_fn, lambda: set(), on_new,
                                interval_seconds=0.05)
        self.assertTrue(watcher.start())
        try:
            self._wait(done)
        finally:
            watcher.stop()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["mac"], "AA:BB:CC:DD:EE:02")
        self.assertEqual(got[0]["nome"], "TV da sala")

    def test_sem_aparelho_novo_nunca_avisa(self):
        chamadas = []

        watcher = DeviceWatcher(lambda: [_dev("AA:BB:CC:DD:EE:01")],
                                lambda: {"AA:BB:CC:DD:EE:01"},
                                chamadas.extend, interval_seconds=0.05)
        self.assertTrue(watcher.start())
        try:
            time.sleep(0.3)
        finally:
            watcher.stop()
        self.assertEqual(chamadas, [])

    def test_erro_no_scan_nao_mata_o_vigia(self):
        calls = {"n": 0}
        got = []
        done = threading.Event()

        def scan_fn():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("rede fora do ar")
            return [_dev("AA:BB:CC:DD:EE:02")]

        def on_new(new):
            got.extend(new)
            done.set()

        watcher = DeviceWatcher(scan_fn, lambda: set(), on_new,
                                interval_seconds=0.05)
        self.assertTrue(watcher.start())
        try:
            self._wait(done)
        finally:
            watcher.stop()
        self.assertEqual(calls["n"], 2)
        self.assertEqual(len(got), 1)

    def test_desligado_nas_settings_nao_inicia(self):
        chamadas = []
        watcher = DeviceWatcher(lambda: [_dev("AA:BB:CC:DD:EE:02")],
                                lambda: set(), chamadas.extend,
                                settings={"alertas_novo_aparelho":
                                          {"enabled": False}},
                                interval_seconds=0.05)
        self.assertFalse(watcher.is_enabled())
        self.assertFalse(watcher.start())
        time.sleep(0.2)
        self.assertEqual(chamadas, [])

    def test_intervalo_minimo_de_um_minuto(self):
        watcher = DeviceWatcher(lambda: [], lambda: set(), lambda n: None,
                                interval_minutes=0)
        self.assertEqual(watcher._interval_seconds, 60.0)
        watcher = DeviceWatcher(lambda: [], lambda: set(), lambda n: None)
        self.assertEqual(watcher._interval_seconds,
                         DEFAULT_INTERVAL_MINUTES * 60.0)

    def test_stop_para_a_thread(self):
        watcher = DeviceWatcher(lambda: [], lambda: set(), lambda n: None,
                                interval_seconds=0.05)
        self.assertTrue(watcher.start())
        self.assertTrue(watcher._thread.is_alive())
        watcher.stop()
        self.assertIsNone(watcher._thread)

    def test_erro_no_callback_nao_mata_o_vigia(self):
        calls = {"n": 0}
        done = threading.Event()

        def scan_fn():
            calls["n"] += 1
            return [_dev("AA:BB:CC:DD:EE:02")]

        def on_new(new):
            if calls["n"] == 1:
                raise RuntimeError("falha ao mostrar o aviso")
            done.set()

        watcher = DeviceWatcher(scan_fn, lambda: set(), on_new,
                                interval_seconds=0.05)
        self.assertTrue(watcher.start())
        try:
            # A 1ª chamada levanta erro no callback; a 2ª deve chegar.
            self._wait(done)
        finally:
            watcher.stop()
        self.assertGreaterEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main()


class TestAlarm(unittest.TestCase):
    def test_alarm_toca_todos_os_tons_numa_thread(self):
        import sys
        import threading
        import types
        from unittest import mock

        import device_alerts as da
        played = []
        done = threading.Event()
        fake = types.SimpleNamespace(Beep=lambda f, ms: (played.append((f, ms)),
                                                          len(played) == len(da.ALARM_TONES) and done.set()))
        with mock.patch.dict(sys.modules, {"winsound": fake}):
            da.alarm()
            self.assertTrue(done.wait(3))
        self.assertEqual(tuple(played), da.ALARM_TONES)

    def test_alarm_sem_winsound_nao_levanta(self):
        import device_alerts as da
        da.alarm(tones=())


class TestConfigAlerta(unittest.TestCase):
    def test_normalize_cfg(self):
        import device_alerts as da
        d = da.normalize_cfg(None)
        self.assertEqual((d["enabled"], d["interval_minutes"], d["repetir"], d["som"], d["notificacao"]),
                         (True, 10, 4, "alarme", True))
        d = da.normalize_cfg({"interval_minutes": "9999", "repetir": -3, "som": "x", "notificacao": 0})
        self.assertEqual((d["interval_minutes"], d["repetir"], d["som"], d["notificacao"]),
                         (1440, 0, "alarme", False))
        self.assertEqual(da.SOUNDS["nenhum"], ())

    def test_notify_so_no_windows_e_sem_shell(self):
        import sys
        from unittest import mock

        import device_alerts as da
        with mock.patch.object(da.threading, "Thread") as thread, \
                mock.patch.object(sys, "platform", "linux"):
            self.assertFalse(da.notify("t", "m"))
            thread.assert_not_called()
