"""Testes do histórico de velocidade com gráfico (1.9.0)."""
import json
import tempfile
import tkinter as tk
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import speed_history


def _when(days_ago=0, hours=0):
    return datetime.now(timezone.utc) - timedelta(days=days_ago, hours=hours)


class TestRecordLoad(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "velocidade_historico.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_e_load_ida_e_volta(self):
        speed_history.record_measurement(120.5, 45.0, 12, when=_when(hours=1), path=self.path)
        speed_history.record_measurement(80.0, 30.0, 20, when=_when(), path=self.path)
        hist = speed_history.load_history(self.path)
        self.assertEqual(len(hist), 2)
        self.assertEqual(hist[0]["download"], 120.5)
        self.assertEqual(hist[1]["upload"], 30.0)
        self.assertEqual(hist[1]["latency"], 20)
        # Ordenado por data: a mais antiga primeiro.
        self.assertLess(hist[0]["time"], hist[1]["time"])

    def test_arquivo_inexistente_devolve_lista_vazia(self):
        self.assertEqual(speed_history.load_history(self.path), [])

    def test_arquivo_corrompido_devolve_lista_vazia(self):
        self.path.write_text("{isto não é json", encoding="utf-8")
        self.assertEqual(speed_history.load_history(self.path), [])
        self.path.write_text('["não é lista"]', encoding="utf-8")
        self.assertEqual(speed_history.load_history(self.path), [])
        # E gravar por cima de um arquivo corrompido funciona.
        speed_history.record_measurement(50.0, 10.0, 15, path=self.path)
        self.assertEqual(len(speed_history.load_history(self.path)), 1)

    def test_entradas_invalidas_sao_descartadas(self):
        self.path.write_text(json.dumps([
            {"time": _when().isoformat(), "download": 100.0, "upload": 20.0, "latency": 10},
            {"time": "não é data", "download": 100.0, "upload": 20.0},
            {"time": _when().isoformat(), "download": -5.0, "upload": 20.0},
            {"time": _when().isoformat(), "download": "abc", "upload": 20.0},
            "texto solto",
        ]), encoding="utf-8")
        hist = speed_history.load_history(self.path)
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["download"], 100.0)


class TestPrune(unittest.TestCase):
    def test_corta_para_500(self):
        hist = [{"time": _when(hours=i).isoformat(), "download": 10.0,
                 "upload": 5.0, "latency": 10} for i in range(600, 0, -1)]
        kept = speed_history.prune_history(hist, now=_when())
        self.assertEqual(len(kept), 500)
        # Ficam as 500 mais recentes (a hora é truncada para segundos ao
        # normalizar, por isso a comparação ignora os microssegundos).
        self.assertEqual(datetime.fromisoformat(kept[0]["time"]),
                         datetime.fromisoformat(hist[100]["time"]).replace(microsecond=0))

    def test_descarta_mais_velhas_que_90_dias(self):
        hist = [
            {"time": _when(days_ago=100).isoformat(), "download": 10.0, "upload": 5.0},
            {"time": _when(days_ago=89).isoformat(), "download": 20.0, "upload": 6.0},
            {"time": _when().isoformat(), "download": 30.0, "upload": 7.0},
        ]
        kept = speed_history.prune_history(hist, now=_when())
        self.assertEqual([e["download"] for e in kept], [20.0, 30.0])


class TestStats(unittest.TestCase):
    def test_media_min_max(self):
        hist = [
            {"time": _when(days_ago=2).isoformat(), "download": 100.0, "upload": 10.0, "latency": 10},
            {"time": _when(days_ago=1).isoformat(), "download": 50.0, "upload": 20.0, "latency": 20},
            {"time": _when().isoformat(), "download": 150.0, "upload": 30.0, "latency": 30},
        ]
        st = speed_history.stats(hist)
        self.assertEqual(st["n"], 3)
        self.assertEqual(st["download"], {"avg": 100.0, "min": 50.0, "max": 150.0})
        self.assertEqual(st["upload"], {"avg": 20.0, "min": 10.0, "max": 30.0})
        self.assertEqual(st["latency_avg"], 20)

    def test_stats_vazio_nao_inventa_numero(self):
        st = speed_history.stats([])
        self.assertEqual(st["n"], 0)
        self.assertIsNone(st["download"]["avg"])
        self.assertIsNone(st["latency_avg"])

    def test_filtro_por_periodo(self):
        hist = [
            {"time": _when(days_ago=40).isoformat(), "download": 10.0, "upload": 1.0},
            {"time": _when(days_ago=3).isoformat(), "download": 100.0, "upload": 10.0},
        ]
        self.assertEqual(speed_history.stats(hist, days=7)["n"], 1)
        self.assertEqual(speed_history.stats(hist, days=90)["n"], 2)
        self.assertEqual(speed_history.stats(hist, days=None)["n"], 2)


class TestChartPoints(unittest.TestCase):
    def test_pontos_dentro_do_canvas_e_x_crescente(self):
        hist = [{"time": _when(days_ago=i).isoformat(), "download": 50.0 + i * 10,
                 "upload": 20.0} for i in (4, 3, 2, 1, 0)]
        down, up, y_max, labels = speed_history.chart_points(hist, 700, 360)
        self.assertEqual(len(down), 5)
        self.assertEqual(len(up), 5)
        self.assertGreater(y_max, 90.0)
        for x, y in down + up:
            self.assertGreaterEqual(x, 0)
            self.assertLessEqual(x, 700)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(y, 360)
        xs = [x for x, _y in down]
        self.assertEqual(xs, sorted(xs))
        self.assertEqual(len(labels), 3)

    def test_sem_medicoes_nao_ha_ponto(self):
        self.assertEqual(speed_history.chart_points([], 700, 360), ([], [], 0, []))


class TestWindow(unittest.TestCase):
    def test_janela_abre_e_mostra_mensagem_sem_medicoes(self):
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("sem display")
        try:
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "v.json"
                win = speed_history.SpeedHistoryWindow(root)
                win._history = speed_history.load_history(path)
                win._redraw()
                win.update_idletasks()
                self.assertIn("Nenhuma medição", win._summary.cget("text"))
                win.destroy()
        finally:
            root.destroy()

    def test_janela_com_medicoes_mostra_resumo(self):
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("sem display")
        try:
            win = speed_history.SpeedHistoryWindow(root)
            win._history = [
                {"time": _when(days_ago=1).isoformat(), "download": 100.0,
                 "upload": 20.0, "latency": 10},
                {"time": _when().isoformat(), "download": 50.0,
                 "upload": 10.0, "latency": 20},
            ]
            win._redraw()
            win.update_idletasks()
            self.assertIn("2 medições", win._summary.cget("text"))
            self.assertIn("75.0", win._summary.cget("text"))  # média de download
            win.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
