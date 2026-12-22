"""Testes do relatório geral de atividades (v1.8.0).

Rode na pasta do projeto:
    python -m unittest tests.test_activity_report -v
O teste da janela é pulado sem display (mesmo padrão dos outros).
"""
import sys
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import activity_report  # noqa: E402
from activity_report import (ActivityReportWindow, activities_to_csv,
                             build_activities_html, collect_activities,
                             filter_activities)

NOW = datetime.now().astimezone()


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _events():
    return [
        {"time": _iso(NOW - timedelta(days=2)),
         "action": "Salvar alterações",
         "detail": "Página Rede Wi-Fi: SSID, senha"},
        {"time": _iso(NOW - timedelta(days=1)),
         "action": "Agendamento", "detail": "Wi-Fi desligado às 23:00"},
        {"time": _iso(NOW - timedelta(hours=1)),
         "action": "Trocar senha do Wi-Fi", "detail": "Rede 2.4 GHz"},
    ]


def _devices():
    return {
        "AA:BB:CC:DD:EE:01": {"first": (NOW - timedelta(days=3)).strftime("%Y-%m-%d %H:%M"),
                             "last": (NOW - timedelta(days=1)).strftime("%Y-%m-%d %H:%M"),
                             "apelido": "Celular do Paulo"},
        "AA:BB:CC:DD:EE:02": {"first": (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M"),
                             "last": (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")},
    }


class TestCollect(unittest.TestCase):
    def test_junta_historico_e_aparelhos_e_ordena(self):
        acts = collect_activities(_events(), _devices())
        self.assertEqual(len(acts), 5)
        whens = [a["when"] for a in acts]
        self.assertEqual(whens, sorted(whens, reverse=True))
        kinds = [a["kind"] for a in acts]
        self.assertIn("alteração", kinds)
        self.assertIn("agendamento", kinds)
        self.assertIn("aparelho novo", kinds)
        # O aparelho com apelido usa o apelido; sem apelido, o MAC.
        summaries = [a["summary"] for a in acts]
        self.assertTrue(any("Celular do Paulo" in s for s in summaries))
        self.assertTrue(any("AA:BB:CC:DD:EE:02" in s for s in summaries))

    def test_filtra_por_periodo(self):
        acts = collect_activities(_events(), _devices(),
                                  since=NOW - timedelta(days=1, hours=1))
        # Só entram: agendamento (1 dia), troca de senha (1 h) e o
        # aparelho visto há 2 h. O resto é mais antigo que o corte.
        self.assertEqual(len(acts), 3)

    def test_evento_sem_horario_e_aparelho_sem_primeira_vez_sao_pulados(self):
        acts = collect_activities(
            [{"action": "Salvar alterações", "detail": "x"},
             {"time": "não é data", "action": "Salvar alterações"}],
            {"AA:BB:CC:DD:EE:03": {"last": "2026-12-22 10:00"}})
        self.assertEqual(acts, [])

    def test_lista_vazia_nao_quebra(self):
        self.assertEqual(collect_activities([], {}), [])
        self.assertEqual(collect_activities(None, None), [])


class TestFilter(unittest.TestCase):
    def setUp(self):
        self.acts = collect_activities(_events(), _devices())

    def test_por_tipo(self):
        self.assertEqual(len(filter_activities(self.acts, kind="alteração")), 2)
        self.assertEqual(len(filter_activities(self.acts, kind="agendamento")), 1)
        self.assertEqual(len(filter_activities(self.acts, kind="aparelho novo")), 2)
        self.assertEqual(filter_activities(self.acts, kind="backup"), [])
        self.assertEqual(len(filter_activities(self.acts, kind=None)), 5)

    def test_por_periodo(self):
        recent = filter_activities(self.acts, since=NOW - timedelta(hours=3))
        self.assertEqual(len(recent), 2)  # troca de senha + aparelho de 2 h


class TestHtmlCsv(unittest.TestCase):
    def test_html_escapa_nome_malicioso_e_mascara_senha(self):
        acts = collect_activities(
            [{"time": _iso(NOW), "action": "Salvar alterações",
              "detail": "senha: segredo123"}],
            {"AA:BB:CC:DD:EE:09": {
                "first": NOW.strftime("%Y-%m-%d %H:%M"),
                "apelido": "<script>alert(1)</script>"}})
        html_doc = build_activities_html(acts)
        self.assertNotIn("<script>", html_doc)
        self.assertIn("&lt;script&gt;", html_doc)
        self.assertNotIn("segredo123", html_doc)
        self.assertIn("senha: ***", html_doc)
        self.assertIn("Total: 2 atividade(s)", html_doc)
        self.assertIn("Alteração: 1", html_doc)
        self.assertIn("Aparelho novo: 1", html_doc)

    def test_html_vazio_mostra_mensagem(self):
        html_doc = build_activities_html([])
        self.assertIn("Nenhuma atividade registrada neste período.", html_doc)
        self.assertNotIn("<table>", html_doc)

    def test_csv_tem_cabecalho_e_uma_linha_por_atividade(self):
        acts = collect_activities(_events(), _devices())
        lines = activities_to_csv(acts).strip().split("\n")
        self.assertEqual(lines[0], "data_hora;tipo;atividade")
        self.assertEqual(len(lines), 1 + len(acts))

    def test_csv_vazio_so_tem_cabecalho(self):
        self.assertEqual(activities_to_csv([]).strip(),
                         "data_hora;tipo;atividade")


class TestWindow(unittest.TestCase):
    def test_janela_abre_lista_filtra_e_mostra_vazio(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        try:
            root.withdraw()
            win = ActivityReportWindow(root, collect_activities(_events(), _devices()))
            self.assertEqual(len(win.tree.get_children()), 5)
            self.assertIn("Total: 5", win._counts.cget("text"))
            win._kind.set("Agendamentos")
            self.assertEqual(len(win.tree.get_children()), 1)
            win._kind.set("Backups")
            self.assertEqual(len(win.tree.get_children()), 0)
            # Sem atividade no filtro, a mensagem de vazio fica empacotada
            # (winfo_ismapped não vale aqui: a janela nunca foi exibida).
            win.update_idletasks()
            self.assertEqual(win._empty.winfo_manager(), "pack")
            win.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
