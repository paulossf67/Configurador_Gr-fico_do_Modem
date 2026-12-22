"""Testes do runner --run-schedules-once e do estado do agendador.

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real, de janela nem de Windows.
"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import schedule  # noqa: E402
from profiles import load_profiles  # noqa: E402


class FakeModem:
    """Modem simulado: registra o que foi chamado."""

    def __init__(self):
        self.logged_in = False
        self.calls = []

    def login(self, user, password):
        if password != "certa":
            raise schedule.ModemError("Usuário ou senha inválidos.")
        self.logged_in = True

    def logout(self):
        self.logged_in = False

    def set_wifi_enabled(self, enabled):
        self.calls.append(("wifi", enabled))

    def reboot(self):
        self.calls.append(("reboot",))


class TestRunner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sched_path = Path(self.tmp.name) / "agendamentos.json"
        self.state_path = Path(self.tmp.name) / "agendamentos_estado.json"
        self.profile = next(p for p in load_profiles() if p.id == "intelbras-gf1200")
        self.events = []
        self._patch_sched = mock.patch.object(
            schedule, "schedules_path", lambda: self.sched_path)
        self._patch_state = mock.patch.object(
            schedule, "scheduler_state_path", lambda: self.state_path)
        self._patch_sched.start()
        self._patch_state.start()

    def tearDown(self):
        self._patch_sched.stop()
        self._patch_state.stop()
        self.tmp.cleanup()

    def _due_schedule(self, kind="wifi_off", minutes_ago=5):
        now = datetime.now() - timedelta(minutes=minutes_ago)
        item = {"id": "teste-1", "kind": kind, "hour": now.hour,
                "minute": now.minute, "days": [now.weekday()], "enabled": True}
        self.sched_path.write_text(json.dumps([item]), encoding="utf-8")
        return now

    def _run(self, password="certa", now=None):
        modem = FakeModem()
        code = schedule.run_schedules_once(
            self.profile, "192.168.0.1", "admin", password,
            make_modem_fn=lambda _h, _p: modem,
            now=now, state_path=self.state_path,
            on_event=lambda s, ok, m: self.events.append(m))
        return code, modem

    def test_devido_executa_e_nao_repete_no_dia(self):
        now = self._due_schedule()
        code, modem = self._run(now=now)
        self.assertEqual(code, 0)
        self.assertEqual(modem.calls, [("wifi", False)])
        self.assertFalse(modem.logged_in)  # deslogou no fim
        # Segunda rodada no mesmo dia: não executa de novo.
        code2, modem2 = self._run(now=now)
        self.assertEqual(code2, 0)
        self.assertEqual(modem2.calls, [])

    def test_reboot_devido(self):
        now = self._due_schedule(kind="reboot")
        code, modem = self._run(now=now)
        self.assertEqual(code, 0)
        self.assertEqual(modem.calls, [("reboot",)])

    def test_sem_nada_devido_nem_conecta(self):
        self.sched_path.write_text("[]", encoding="utf-8")
        factory = mock.Mock(side_effect=AssertionError("não devia conectar"))
        code = schedule.run_schedules_once(
            self.profile, "192.168.0.1", "admin", "certa",
            make_modem_fn=factory, state_path=self.state_path,
            on_event=lambda s, ok, m: self.events.append(m))
        self.assertEqual(code, 0)
        factory.assert_not_called()

    def test_devido_sem_senha_nao_conecta_e_sai_0(self):
        self._due_schedule()
        factory = mock.Mock(side_effect=AssertionError("não devia conectar"))
        code = schedule.run_schedules_once(
            self.profile, "192.168.0.1", "admin", "",
            make_modem_fn=factory, state_path=self.state_path,
            on_event=lambda s, ok, m: self.events.append(m))
        self.assertEqual(code, 0)
        factory.assert_not_called()
        self.assertTrue(any("sem senha" in m for m in self.events))

    def test_senha_errada_nao_quebra_e_sai_0(self):
        self._due_schedule()
        code, modem = self._run(password="errada")
        self.assertEqual(code, 0)
        self.assertEqual(modem.calls, [])

    def test_estado_persiste_entre_instancias(self):
        now = self._due_schedule()
        s1 = schedule.Scheduler(lambda: None, state_path=self.state_path)
        self.assertEqual(len(s1.due_now(now)), 1)
        # Simula um disparo: marca e grava.
        s1._fired["teste-1"] = now.date()
        s1._save_state()
        s2 = schedule.Scheduler(lambda: None, state_path=self.state_path)
        self.assertEqual(s2.due_now(now), [])

    def test_instalar_tarefa_fora_do_windows(self):
        # Simula Linux (sem isso, no Windows o teste criaria uma tarefa REAL
        # no Agendador e gravaria um agendar.bat com a senha).
        with mock.patch.object(schedule.sys, "platform", "linux"), \
                mock.patch("subprocess.run") as run:
            ok, msg = schedule.install_windows_task("senha")
            run.assert_not_called()
        self.assertFalse(ok)
        self.assertIn("Windows", msg)


if __name__ == "__main__":
    unittest.main()
