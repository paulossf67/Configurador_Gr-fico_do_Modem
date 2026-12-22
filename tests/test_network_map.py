"""Testes do mapa gráfico da rede (network_map.py).

Rode na pasta do projeto:
    python -m unittest tests.test_network_map -v
Não precisa de modem real. A lógica pura (layout e cores) não precisa
de display; a janela em si é pulada sem display (mesmo padrão dos
outros arquivos de teste).
"""
import math
import sys
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import network_map as nm  # noqa: E402

W, H = 860, 520


def _dev(i, tipo="", nome=""):
    return {"ip": f"192.168.0.{10 + i}", "mac": f"AA:BB:CC:DD:EE:{i:02X}",
            "nome": nome or f"aparelho-{i}", "fabricante": "Teste",
            "tipo": tipo, "apelido": "", "primeira": "2026-12-22 10:00",
            "ultima": "2026-12-22 11:00"}


class TestComputeLayout(unittest.TestCase):
    def test_zero_aparelhos(self):
        self.assertEqual(nm.compute_layout([], W, H), [])

    def test_um_aparelho(self):
        nodes = nm.compute_layout([_dev(0, "Celular/tablet")], W, H)
        self.assertEqual(len(nodes), 1)
        node = nodes[0]
        self.assertEqual((node["ip"], node["mac"]), ("192.168.0.10", "AA:BB:CC:DD:EE:00"))
        self.assertEqual(node["nome"], "aparelho-0")
        self.assertEqual(node["tipo"], "Celular/tablet")
        # num círculo ao redor do centro (raio > 0 e dentro do canvas)
        cx, cy = W / 2, H / 2
        dist = math.hypot(node["x"] - cx, node["y"] - cy)
        self.assertGreater(dist, 50)
        self.assertTrue(0 <= node["x"] <= W and 0 <= node["y"] <= H)

    def test_cinco_aparelhos_um_circulo(self):
        devs = [_dev(i, "Computador") for i in range(5)]
        nodes = nm.compute_layout(devs, W, H)
        self.assertEqual(len(nodes), 5)
        cx, cy = W / 2, H / 2
        dists = [math.hypot(n["x"] - cx, n["y"] - cy) for n in nodes]
        # um círculo só: todos à mesma distância do centro
        self.assertLess(max(dists) - min(dists), 2)
        self._assert_dentro_e_distintos(nodes)

    def test_vinte_aparelhos_dois_circulos(self):
        devs = [_dev(i, "Celular/tablet") for i in range(20)]
        nodes = nm.compute_layout(devs, W, H)
        self.assertEqual(len(nodes), 20)
        cx, cy = W / 2, H / 2
        dists = sorted(math.hypot(n["x"] - cx, n["y"] - cy) for n in nodes)
        # dois círculos: 8 no de dentro, 12 no de fora (x/y arredondados
        # para inteiro variam a distância em ±1 px, por isso a tolerância)
        inner, outer = dists[:8], dists[8:]
        self.assertEqual(len(inner), 8)
        self.assertEqual(len(outer), 12)
        self.assertLess(max(inner) - min(inner), 2)
        self.assertLess(max(outer) - min(outer), 2)
        self.assertGreater(min(outer) - max(inner), 10)
        self._assert_dentro_e_distintos(nodes)

    def test_sem_nome_mostra_ip(self):
        dev = _dev(0)
        dev["nome"] = ""
        node = nm.compute_layout([dev], W, H)[0]
        self.assertEqual(node["nome"], "192.168.0.10")

    def test_apelido_tem_prioridade_no_nome(self):
        dev = _dev(0, nome="Galaxy")
        dev["apelido"] = "Celular do Paulo"
        node = nm.compute_layout([dev], W, H)[0]
        self.assertEqual(node["nome"], "Celular do Paulo")

    def _assert_dentro_e_distintos(self, nodes):
        for n in nodes:
            self.assertTrue(nm.NODE_R <= n["x"] <= W - nm.NODE_R)
            self.assertTrue(nm.NODE_R <= n["y"] <= H - nm.NODE_R)
        for i, a in enumerate(nodes):
            for b in nodes[i + 1:]:
                dist = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                self.assertGreater(dist, 2 * nm.NODE_R,
                                   f"nós {a['ip']} e {b['ip']} no mesmo lugar")


class TestColorForType(unittest.TestCase):
    def test_tipos_conhecidos(self):
        casos = {
            "Roteador/modem": "#2563eb",
            "Celular/tablet": "#16a34a",
            "Celular/PC": "#16a34a",
            "Computador": "#7c3aed",
            "TV/streaming": "#ea580c",
            "Impressora": "#0891b2",
            "Câmera": "#dc2626",
            "Videogame": "#db2777",
            "Placa (Raspberry Pi)": "#65a30d",
            "Apple": "#475569",
        }
        for tipo, cor in casos.items():
            with self.subTest(tipo=tipo):
                self.assertEqual(nm.color_for_type(tipo), cor)

    def test_tipo_desconhecido_e_vazio(self):
        self.assertEqual(nm.color_for_type("Fogão inteligente"), nm.OTHER_COLOR)
        self.assertEqual(nm.color_for_type(""), nm.OTHER_COLOR)
        self.assertEqual(nm.color_for_type(None), nm.OTHER_COLOR)

    def test_cores_sao_hex_validos(self):
        for cor in list(nm.TYPE_COLORS.values()) + [nm.OTHER_COLOR]:
            self.assertRegex(cor, r"^#[0-9a-f]{6}$")


class TestNetworkMapWindow(unittest.TestCase):
    def test_janela_abre_com_aparelhos_e_mostra_mapa(self):
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("sem display")
        try:
            devs = [_dev(i, "Celular/tablet") for i in range(3)]
            win = nm.NetworkMapWindow(root, devs, modem_ip="192.168.0.1")
            win.update_idletasks()
            win._draw()  # o <Configure> redesenha sozinho na janela real;
            # aqui o teste força o redesenho com o tamanho final do canvas
            self.assertTrue(win.winfo_exists())
            # modem desenhado no centro do canvas
            # _draw usa no mínimo 200x200 quando o canvas ainda não tem tamanho
            cx = max(win.canvas.winfo_width(), 200) / 2
            cy = max(win.canvas.winfo_height(), 200) / 2
            items = win.canvas.find_withtag("modem")
            self.assertTrue(items)
            x0, y0, x1, y1 = win.canvas.bbox(items[0])  # só o círculo (o IP fica abaixo, com a mesma tag)
            self.assertAlmostEqual((x0 + x1) / 2, cx, delta=2)
            self.assertAlmostEqual((y0 + y1) / 2, cy, delta=2)
            # 3 nós + modem
            self.assertEqual(len(win._nodes), 3)
            self.assertIn("3 aparelho(s)", win.info.cget("text"))
            win.destroy()
        finally:
            root.destroy()

    def test_janela_vazia_mostra_mensagem(self):
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("sem display")
        try:
            # lista vazia: impede o scan automático e confere a mensagem
            with mock.patch.object(nm.NetworkMapWindow, "start", lambda self: None):
                win = nm.NetworkMapWindow(root, [], modem_ip="192.168.0.1")
            win.update_idletasks()
            win._draw()
            textos = [win.canvas.itemcget(i, "text")
                      for i in win.canvas.find_all()
                      if win.canvas.type(i) == "text"]
            self.assertTrue(any("Nenhum aparelho encontrado" in t for t in textos))
            win.destroy()
        finally:
            root.destroy()



class TestEncerramento(unittest.TestCase):
    def test_varredura_que_cai_no_encerramento_nao_registra_erro(self):
        import time
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError:
            self.skipTest("sem display")
        try:
            boom = RuntimeError("cannot schedule new futures after interpreter shutdown")
            with mock.patch.object(nm.netscan, "scan", side_effect=boom), \
                    self.assertNoLogs(nm.logger, level="ERROR"):
                win = nm.NetworkMapWindow(root, devices_list=None, modem_ip="10.0.0.1")
                end = time.time() + 1
                while time.time() < end:
                    root.update()
                    time.sleep(0.02)
            self.assertTrue(win._queue.empty())  # nada de resultado de erro para a tela
            win.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
