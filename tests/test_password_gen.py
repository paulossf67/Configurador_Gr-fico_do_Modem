"""Testes do gerador de senha forte (password_gen.py)."""
import os
import re
import string
import sys
import tkinter as tk
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from password_gen import (DEFAULT_LEN, MAX_LEN, MIN_LEN, PasswordGenWindow,
                          generate_password, password_strength_label)


class TestGeneratePassword(unittest.TestCase):
    def test_tamanho_pedido_respeitado(self):
        for n in (8, 16, 32, 63):
            self.assertEqual(len(generate_password(n)), n)

    def test_tamanho_abaixo_do_minimo_vira_8(self):
        self.assertEqual(len(generate_password(5)), 8)
        self.assertEqual(len(generate_password(1)), 8)
        self.assertEqual(len(generate_password(0)), 8)

    def test_tamanho_acima_do_maximo_vira_63(self):
        self.assertEqual(len(generate_password(100)), 63)
        self.assertEqual(len(generate_password(64)), 63)

    def test_tamanho_padrao(self):
        self.assertEqual(len(generate_password()), DEFAULT_LEN)

    def test_contem_um_de_cada_classe_ativada(self):
        pwd = generate_password(16)
        self.assertTrue(any(c.isupper() for c in pwd), pwd)
        self.assertTrue(any(c.islower() for c in pwd), pwd)
        self.assertTrue(any(c.isdigit() for c in pwd), pwd)
        self.assertTrue(any(c in "!@#$%^&*?" for c in pwd), pwd)

    def test_classe_desativada_nao_precisa_aparecer(self):
        # Sem símbolos: nada garante símbolo, mas as outras classes sim.
        pwd = generate_password(16, symbols=False)
        self.assertTrue(any(c.isupper() for c in pwd))
        self.assertTrue(any(c.islower() for c in pwd))
        self.assertTrue(any(c.isdigit() for c in pwd))

    def test_so_uma_classe(self):
        pwd = generate_password(12, upper=False, lower=True,
                                digits=False, symbols=False)
        self.assertTrue(all(c.islower() for c in pwd), pwd)

    def test_duas_senhas_sao_diferentes(self):
        self.assertNotEqual(generate_password(16), generate_password(16))

    def test_nenhuma_classe_ativada_usa_todas(self):
        pwd = generate_password(16, upper=False, lower=False,
                                digits=False, symbols=False)
        self.assertEqual(len(pwd), 16)
        self.assertTrue(any(c.isupper() for c in pwd))
        self.assertTrue(any(c.islower() for c in pwd))
        self.assertTrue(any(c.isdigit() for c in pwd))

    def test_nao_usa_random(self):
        # A senha tem que vir de `secrets`, nunca de `random`.
        src = Path(__file__).resolve().parent.parent.joinpath(
            "password_gen.py").read_text(encoding="utf-8")
        for line in src.splitlines():
            self.assertFalse(
                re.match(r"\s*(import|from)\s+random\b", line),
                f"linha proibida: {line!r}")
        self.assertIn("import secrets", src)


class TestStrengthLabel(unittest.TestCase):
    def test_senha_fraca(self):
        label, score = password_strength_label("12345678")
        self.assertEqual(label, "fraca")
        self.assertEqual(score, 0)

    def test_senha_curta_fraca(self):
        label, _ = password_strength_label("abc")
        self.assertEqual(label, "fraca")

    def test_senha_forte(self):
        label, score = password_strength_label("aB3!xY9#qW2$zT7&")
        self.assertEqual(label, "forte")
        self.assertEqual(score, 4)

    def test_senha_vazia_fraca(self):
        label, score = password_strength_label("")
        self.assertEqual(label, "fraca")
        self.assertEqual(score, 0)


class TestPasswordGenWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
            self.root.withdraw()
        except tk.TclError:
            self.skipTest("sem display")

    def tearDown(self):
        if hasattr(self, "root"):
            try:
                self.root.destroy()
            except tk.TclError:
                pass

    def test_janela_abre_com_senha_forte(self):
        received = []
        win = PasswordGenWindow(self.root, ssid="MinhaRede",
                                on_apply=received.append)
        try:
            pwd = win.pwd.get()
            self.assertEqual(len(pwd), DEFAULT_LEN)
            label, _ = password_strength_label(pwd)
            self.assertEqual(label, "forte")
            self.assertFalse(win.btn_apply.instate(["disabled"]))
        finally:
            win.destroy()

    def test_sem_callback_botao_desabilitado(self):
        win = PasswordGenWindow(self.root, ssid="MinhaRede")
        try:
            self.assertTrue(win.btn_apply.instate(["disabled"]))
        finally:
            win.destroy()

    def test_gerar_outra_troca_a_senha(self):
        win = PasswordGenWindow(self.root, ssid="MinhaRede")
        try:
            first = win.pwd.get()
            win._generate()
            self.assertNotEqual(win.pwd.get(), first)
        finally:
            win.destroy()

    def test_usar_esta_senha_chama_callback_e_fecha(self):
        received = []
        win = PasswordGenWindow(self.root, ssid="MinhaRede",
                                on_apply=received.append)
        pwd = win.pwd.get()
        win._apply()
        self.assertEqual(received, [pwd])
        self.assertFalse(win.winfo_exists())


if __name__ == "__main__":
    unittest.main()
