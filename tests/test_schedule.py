"""Testes do bloqueio de aparelho e do agendamento de Wi-Fi.

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real nem de janela: o Modem é simulado.
"""
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import schedule as sched_mod  # noqa: E402
from modem import Modem, ModemError  # noqa: E402
from profiles import GENERIC, INTELBRAS_GF1200  # noqa: E402


class TestAgendamentosArquivo(unittest.TestCase):
    def test_salvar_e_carregar(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "agendamentos.json"
            items = [{"kind": "wifi_off", "hour": 22, "minute": 0,
                      "days": [0, 1, 2, 3, 4], "enabled": True},
                     {"kind": "reboot", "hour": 3, "minute": 30,
                      "days": [5, 6], "enabled": False}]
            saved = sched_mod.save_schedules(items, path)
            self.assertEqual(len(saved), 2)
            loaded = sched_mod.load_schedules(path)
            self.assertEqual(loaded, saved)
            self.assertEqual(loaded[0]["id"], "wifi_off-2200-01234")

    def test_carregar_ignora_invalidos_e_arquivo_ausente(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "agendamentos.json"
            self.assertEqual(sched_mod.load_schedules(path), [])  # não existe
            path.write_text('[{"kind": "wifi_off", "hour": 25, "minute": 0, "days": [0]},'
                            '{"kind": "nada", "hour": 1, "minute": 0, "days": [0]},'
                            '{"kind": "wifi_on", "hour": 7, "minute": 0, "days": [0]}]',
                            encoding="utf-8")
            loaded = sched_mod.load_schedules(path)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["kind"], "wifi_on")


class TestProximaExecucao(unittest.TestCase):
    def setUp(self):
        self.sched = {"kind": "wifi_off", "hour": 22, "minute": 0,
                      "days": [0], "enabled": True}  # só segunda

    def test_hoje_antes_da_hora(self):
        # 2026-12-21 é segunda-feira.
        now = datetime(2026, 12, 21, 21, 0)
        self.assertEqual(sched_mod.next_run(self.sched, now),
                         datetime(2026, 12, 21, 22, 0))

    def test_hoje_depois_da_hora_vai_para_a_proxima_semana(self):
        now = datetime(2026, 12, 21, 23, 0)
        self.assertEqual(sched_mod.next_run(self.sched, now),
                         datetime(2026, 12, 28, 22, 0))

    def test_outro_dia_vai_para_a_proxima_segunda(self):
        now = datetime(2026, 12, 23, 10, 0)  # quarta
        self.assertEqual(sched_mod.next_run(self.sched, now),
                         datetime(2026, 12, 28, 22, 0))

    def test_sem_dias_nao_tem_proxima(self):
        self.assertIsNone(sched_mod.next_run({**self.sched, "days": []},
                                             datetime(2026, 12, 21, 21, 0)))


class FakeModem:
    """Modem simulado para o Scheduler: registra as ações pedidas."""

    def __init__(self):
        self.actions = []

    def set_wifi_enabled(self, enabled):
        self.actions.append(("wifi", enabled))

    def reboot(self):
        self.actions.append(("reboot",))


class TestScheduler(unittest.TestCase):
    def _scheduler(self, modem, path):
        events = []
        sched = sched_mod.Scheduler(lambda: modem,
                                    on_event=lambda s, ok, m: events.append((ok, m)))
        # O Scheduler lê do arquivo: aponta para o arquivo de teste.
        orig_load = sched_mod.load_schedules
        sched_mod.load_schedules = lambda p=None: orig_load(path)
        self.addCleanup(lambda: setattr(sched_mod, "load_schedules", orig_load))
        return sched, events

    def _write(self, path, items):
        sched_mod.save_schedules(items, path)

    def test_sem_modem_nao_quebra_e_tenta_de_novo(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "agendamentos.json"
            self._write(path, [{"kind": "wifi_off", "hour": 22, "minute": 0,
                                "days": [0], "enabled": True}])
            sched, events = self._scheduler(None, path)
            sched._check(datetime(2026, 12, 21, 22, 0))  # segunda 22:00
            self.assertEqual(len(events), 1)
            self.assertFalse(events[0][0])
            self.assertIn("sem modem conectado", events[0][1])
            # Não marcou como disparado: tenta de novo 1 minuto depois.
            sched._check(datetime(2026, 12, 21, 22, 1))
            self.assertEqual(len(events), 2)

    def test_executa_e_nao_repete_no_mesmo_dia(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "agendamentos.json"
            self._write(path, [{"kind": "wifi_off", "hour": 22, "minute": 0,
                                "days": [0], "enabled": True}])
            modem = FakeModem()
            sched, events = self._scheduler(modem, path)
            sched._check(datetime(2026, 12, 21, 22, 0))
            self.assertEqual(modem.actions, [("wifi", False)])
            self.assertTrue(events[0][0])
            sched._check(datetime(2026, 12, 21, 22, 1))  # não repete hoje
            self.assertEqual(modem.actions, [("wifi", False)])
            self.assertEqual(len(events), 1)

    def test_fora_da_hora_nao_executa(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "agendamentos.json"
            self._write(path, [{"kind": "reboot", "hour": 3, "minute": 30,
                                "days": [0, 1, 2, 3, 4, 5, 6], "enabled": True}])
            modem = FakeModem()
            sched, events = self._scheduler(modem, path)
            sched._check(datetime(2026, 12, 21, 10, 0))
            self.assertEqual(modem.actions, [])
            self.assertEqual(events, [])


class TestBloqueio(unittest.TestCase):
    def test_padrao_levanta_erro_claro(self):
        m = Modem("192.168.0.1")
        with self.assertRaises(ModemError) as ctx:
            m.block_device("AA:BB:CC:DD:EE:FF")
        self.assertIn("não tem bloqueio", str(ctx.exception))
        with self.assertRaises(ModemError):
            m.unblock_device("AA:BB:CC:DD:EE:FF")
        with self.assertRaises(ModemError) as ctx:
            m.reboot()
        self.assertIn("não tem reinício", str(ctx.exception))

    def test_mac_invalido(self):
        m = Modem("192.168.0.1")
        with self.assertRaises(ModemError):
            m.block_device("não é um mac")

    def test_generico_com_campo_mac_envia(self):
        prof = replace(GENERIC, pages={"Filtro MAC": "mac_filter.asp"})
        m = Modem("192.168.0.1", profile=prof)
        html = ('<form action="mac_filter.cgi" method="post">'
                '<input type="hidden" name="token" value="abc">'
                '<input type="text" name="mac_address">'
                '<input type="checkbox" name="enable" value="1" checked>'
                '</form>')
        sent = []
        m.get = lambda page: html
        m.submit = lambda page, form, values: sent.append(values)
        self.assertTrue(m.block_device("aa-bb-cc-dd-ee-ff"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["mac_address"], "AA:BB:CC:DD:EE:FF")
        self.assertEqual(sent[0]["token"], "abc")

    def test_generico_sem_pagina_ou_sem_campo_erro_claro(self):
        m = Modem("192.168.0.1")  # GENERIC sem páginas
        with self.assertRaises(ModemError) as ctx:
            m.block_device("AA:BB:CC:DD:EE:FF")
        self.assertIn("não tem bloqueio", str(ctx.exception))
        prof = replace(GENERIC, pages={"Filtro MAC": "mac_filter.asp"})
        m2 = Modem("192.168.0.1", profile=prof)
        m2.get = lambda page: "<html>sem formulário aqui</html>"
        with self.assertRaises(ModemError) as ctx:
            m2.block_device("AA:BB:CC:DD:EE:FF")
        self.assertIn("campo de endereço MAC", str(ctx.exception))

    def test_wifi_generico_liga_e_desliga(self):
        prof = replace(GENERIC, pages={"Rede Wi-Fi": "wireless.asp"})
        html = ('<form action="wireless.cgi" method="post">'
                '<input type="hidden" name="token" value="x">'
                '<input type="text" name="ssid" value="MinhaRede">'
                '<input type="checkbox" name="enable" value="1" checked>'
                '</form>')
        for enabled, expected in ((True, "1"), (False, None)):
            m = Modem("192.168.0.1", profile=prof)
            sent = []
            m.get = lambda page: html
            m.submit = lambda page, form, values: sent.append(values)
            self.assertTrue(m.set_wifi_enabled(enabled))
            self.assertEqual(sent[0].get("enable"), expected)
            self.assertEqual(sent[0]["ssid"], "MinhaRede")  # resto mantido

    def test_wifi_generico_sem_campo_erro_claro(self):
        prof = replace(GENERIC, pages={"Rede Wi-Fi": "wireless.asp"})
        m = Modem("192.168.0.1", profile=prof)
        m.get = lambda page: ('<form action="x" method="post">'
                              '<input type="text" name="ssid" value="Rede"></form>')
        with self.assertRaises(ModemError) as ctx:
            m.set_wifi_enabled(False)
        self.assertIn("ligar/desligar", str(ctx.exception))

    def test_intelbras_liga_desliga_pela_api(self):
        from intelbras import IntelbrasModem
        m = IntelbrasModem("192.168.0.1", INTELBRAS_GF1200)
        nets = [{"id": 1, "ssid": "Rede24", "enabled": True},
                {"id": 2, "ssid": "Rede5", "enabled": True}]
        calls = []
        m.wifi = lambda: nets
        m.set_wifi = lambda net, **kw: calls.append((net["id"], kw.get("enabled")))
        m.apply = lambda: calls.append(("apply",))
        self.assertTrue(m.set_wifi_enabled(False))
        self.assertEqual(calls, [(1, False), (2, False), ("apply",)])


if __name__ == "__main__":
    unittest.main()
