"""Testes do histórico de alterações (history_log.py).

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Não precisa de modem real nem de janela.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import history_log  # noqa: E402


class TestHistoryLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "historico.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_grava_e_le_evento(self):
        history_log.log_event("Salvar alterações", "Página Rede Wi-Fi: ssid",
                              path=self.path)
        events = history_log.load_events(path=self.path)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "Salvar alterações")
        self.assertIn("ssid", events[0]["detail"])
        self.assertIn("T", events[0]["time"])  # ISO com data e hora

    def test_nunca_grava_senha(self):
        history_log.log_event("Trocar senha do Wi-Fi",
                              "senha: segredo123", path=self.path)
        history_log.log_event("Salvar alterações",
                              "password=abc123, ssid", path=self.path)
        history_log.log_event("Agendamento",
                              "psk: outra-senha", path=self.path)
        events = history_log.load_events(path=self.path)
        for e in events:
            self.assertNotIn("segredo123", e["detail"])
            self.assertNotIn("abc123", e["detail"])
            self.assertNotIn("outra-senha", e["detail"])
            self.assertIn("***", e["detail"])

    def test_mais_recente_primeiro_e_limite(self):
        for i in range(5):
            history_log.log_event(f"Ação {i}", f"detalhe {i}", path=self.path)
        events = history_log.load_events(limit=3, path=self.path)
        self.assertEqual([e["action"] for e in events],
                         ["Ação 4", "Ação 3", "Ação 2"])

    def test_limpa_historico(self):
        history_log.log_event("Salvar alterações", "x", path=self.path)
        history_log.clear_events(path=self.path)
        self.assertEqual(history_log.load_events(path=self.path), [])
        self.assertFalse(self.path.exists())

    def test_arquivo_invalido_nao_quebra(self):
        self.path.write_text("{não é json", encoding="utf-8")
        self.assertEqual(history_log.load_events(path=self.path), [])
        # ... e gravar por cima funciona
        history_log.log_event("Salvar alterações", "x", path=self.path)
        self.assertEqual(len(history_log.load_events(path=self.path)), 1)

    def test_gravar_num_lugar_invalido_nao_levanta(self):
        ruim = Path(self.tmp.name) / "arquivo.txt" / "historico.json"
        Path(self.tmp.name, "arquivo.txt").write_text("sou um arquivo", encoding="utf-8")
        history_log.log_event("Salvar alterações", "x", path=ruim)  # não levanta

    def test_apara_os_mais_antigos(self):
        with mock.patch.object(history_log, "_MAX_EVENTS", 3):
            for i in range(5):
                history_log.log_event(f"Ação {i}", "", path=self.path)
        events = history_log.load_events(path=self.path)
        self.assertEqual([e["action"] for e in events],
                         ["Ação 4", "Ação 3", "Ação 2"])


if __name__ == "__main__":
    unittest.main()
