"""Testes do modo escuro e da janela "Sobre" (v1.6.0).

Rode na pasta do projeto:
    python -m unittest discover -s tests -v
Os testes de paleta não precisam de janela; os de Tkinter são pulados
sem display (mesmo padrão dos outros arquivos de teste).
"""
import json
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ui_style  # noqa: E402


def _luminance(hex_color):
    """Luminância relativa (WCAG) de uma cor #rrggbb."""
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _contrast(a, b):
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


class TestPalettes(unittest.TestCase):
    def test_paleta_clara_nao_mudou(self):
        # Os nomes antigos continuam sendo a paleta clara de sempre.
        self.assertEqual(ui_style.PRIMARY, "#2563eb")
        self.assertEqual(ui_style.BG, "#eef2f7")
        self.assertEqual(ui_style.SURFACE, "#ffffff")
        self.assertEqual(ui_style.TEXT, "#1e293b")
        self.assertEqual(ui_style.MUTED, "#64748b")
        self.assertEqual(ui_style.BORDER, "#dbe2ea")
        self.assertEqual(ui_style.DANGER, "#dc2626")

    def test_os_dois_temas_tem_as_mesmas_chaves(self):
        light = ui_style.theme_colors(False)
        dark = ui_style.theme_colors(True)
        self.assertEqual(set(light), set(dark))
        for name, pal in (("claro", light), ("escuro", dark)):
            for key, value in pal.items():
                self.assertTrue(value.startswith("#"), f"{name}.{key} não é cor: {value}")

    def test_escuro_e_mesmo_escuro_e_legivel(self):
        light, dark = ui_style.theme_colors(False), ui_style.theme_colors(True)
        self.assertLess(_luminance(dark["bg"]), _luminance(light["bg"]))
        self.assertLess(_luminance(dark["surface"]), _luminance(light["surface"]))
        for name, pal in (("claro", light), ("escuro", dark)):
            self.assertGreaterEqual(_contrast(pal["text"], pal["bg"]), 4.5,
                                    f"texto/fundo sem contraste no tema {name}")
            self.assertGreaterEqual(_contrast(pal["text"], pal["surface"]), 4.5,
                                    f"texto/cartão sem contraste no tema {name}")
            self.assertGreaterEqual(_contrast(pal["muted"], pal["bg"]), 3.0,
                                    f"texto secundário sem contraste no tema {name}")
            self.assertGreaterEqual(_contrast("#ffffff", pal["primary"]), 3.0,
                                    f"texto branco no botão sem contraste no tema {name}")

    def test_tema_salvo(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.json"
            with mock.patch.object(ui_style, "_settings_path", return_value=path):
                self.assertEqual(ui_style.saved_theme(), "light")  # sem arquivo
                path.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
                self.assertEqual(ui_style.saved_theme(), "dark")
                path.write_text(json.dumps({"theme": "banana"}), encoding="utf-8")
                self.assertEqual(ui_style.saved_theme(), "light")  # inválido
                path.write_text("{não é json", encoding="utf-8")
                self.assertEqual(ui_style.saved_theme(), "light")

    def test_set_theme_name(self):
        try:
            ui_style.set_theme_name("dark")
            self.assertTrue(ui_style.is_dark())
            ui_style.set_theme_name("light")
            self.assertFalse(ui_style.is_dark())
            ui_style.set_theme_name("qualquer coisa")
            self.assertFalse(ui_style.is_dark())
        finally:
            ui_style.set_theme_name("light")


class TestFontSize(unittest.TestCase):
    """Tamanho da letra (1.7.0): salvo em config.json ("fonte", 8–16)."""

    def tearDown(self):
        ui_style.set_font_size(10)

    def test_saved_font_size(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.json"
            with mock.patch.object(ui_style, "_settings_path", return_value=path):
                self.assertEqual(ui_style.saved_font_size(), 10)  # sem arquivo
                path.write_text(json.dumps({"fonte": 14}), encoding="utf-8")
                self.assertEqual(ui_style.saved_font_size(), 14)
                path.write_text(json.dumps({"fonte": 99}), encoding="utf-8")
                self.assertEqual(ui_style.saved_font_size(), 16)  # teto
                path.write_text(json.dumps({"fonte": 2}), encoding="utf-8")
                self.assertEqual(ui_style.saved_font_size(), 8)  # piso
                path.write_text(json.dumps({"fonte": "banana"}), encoding="utf-8")
                self.assertEqual(ui_style.saved_font_size(), 10)  # inválido
                path.write_text("{não é json", encoding="utf-8")
                self.assertEqual(ui_style.saved_font_size(), 10)
                path.write_text(json.dumps(["não", "é", "objeto"]), encoding="utf-8")
                self.assertEqual(ui_style.saved_font_size(), 10)

    def test_saved_appearance_junta_tema_e_fonte(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.json"
            path.write_text(json.dumps({"theme": "dark", "fonte": 12}), encoding="utf-8")
            with mock.patch.object(ui_style, "_settings_path", return_value=path):
                self.assertEqual(ui_style.saved_appearance(), ("dark", 12))

    def test_set_font_size(self):
        try:
            self.assertEqual(ui_style.set_font_size(14), 14)
            self.assertEqual(ui_style._font()[1], 14)
            self.assertEqual(ui_style.set_font_size(99), 16)
            self.assertEqual(ui_style.set_font_size(2), 8)
        finally:
            ui_style.set_font_size(10)


def _needs_display(test):
    """Decorator: pula o teste sem display, como nos outros arquivos."""
    def wrapper(self):
        try:
            root = tk.Tk()
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"sem display: {e}")
        try:
            return test(self, root)
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass
    return wrapper


class TestThemeTk(unittest.TestCase):
    def tearDown(self):
        ui_style.set_theme_name("light")
        ui_style.set_font_size(10)

    @_needs_display
    def test_apply_style_nos_dois_temas(self, root):
        ui_style.set_theme(root, False)
        self.assertEqual(root.cget("background"), ui_style.LIGHT["bg"])
        ui_style.set_theme(root, True)
        self.assertEqual(root.cget("background"), ui_style.DARK["bg"])
        style = ui_style.apply_style(root)
        self.assertEqual(style.lookup("TLabel", "foreground"),
                         ui_style.DARK["text"])

    @_needs_display
    def test_header_e_listbox_seguem_o_tema(self, root):
        ui_style.set_theme(root, True)
        header = ui_style.make_header(root, "Titulo", "Subtitulo")
        self.assertEqual(header.cget("background"), ui_style.DARK["primary"])
        box = tk.Listbox(root)
        ui_style.style_listbox(box)
        self.assertEqual(box.cget("background"), ui_style.DARK["surface"])
        self.assertEqual(box.cget("foreground"), ui_style.DARK["text"])

    @_needs_display
    def test_app_abre_nos_dois_temas_e_alterna(self, root):
        import app as app_mod

        root.destroy()  # o App cria a própria janela principal
        with tempfile.TemporaryDirectory() as d:
            settings = Path(d) / "config.json"
            settings.write_text(json.dumps({"theme": "dark"}), encoding="utf-8")
            with mock.patch.object(ui_style, "_settings_path", return_value=settings), \
                 mock.patch.object(app_mod, "SETTINGS", settings):
                ui_style.set_theme_name("dark")
                a = app_mod.App()
                try:
                    self.assertEqual(a.cget("background"), ui_style.DARK["bg"])
                    self.assertEqual(a.btn_theme.cget("text"), "Modo claro")
                    # Alterna para claro e salva a escolha.
                    app_mod.toggle_theme(a)
                    self.assertFalse(ui_style.is_dark())
                    self.assertEqual(a.btn_theme.cget("text"), "Modo escuro")
                    self.assertEqual(a.cget("background"), ui_style.LIGHT["bg"])
                    saved = json.loads(settings.read_text(encoding="utf-8"))
                    self.assertEqual(saved.get("theme"), "light")
                    # ... e de volta para escuro.
                    app_mod.toggle_theme(a)
                    self.assertTrue(ui_style.is_dark())
                    self.assertEqual(
                        json.loads(settings.read_text(encoding="utf-8")).get("theme"),
                        "dark")
                finally:
                    a._on_close()

    @_needs_display
    def test_apply_style_aplica_tamanho_da_fonte(self, root):
        # O tamanho da letra tem que chegar aos estilos ttk e às
        # fontes nomeadas do Tk — antes da 1.7.0 os estilos ficavam
        # sempre em 10, e só a aba de texto mudava.
        import tkinter.font as tkfont

        try:
            ui_style.apply_style(root, font_size=14)
            self.assertEqual(ui_style.FONT_SIZE, 14)
            style = ttk.Style(root)
            self.assertIn("14", str(style.lookup("TButton", "font")))
            self.assertIn("14", str(style.lookup("TLabel", "font")))
            self.assertEqual(tkfont.nametofont("TkDefaultFont").actual()["size"], 14)
            ui_style.set_theme(root, True, font_size=12)
            self.assertEqual(ui_style.FONT_SIZE, 12)
            self.assertIn("12", str(style.lookup("TButton", "font")))
            self.assertEqual(root.cget("background"), ui_style.DARK["bg"])
        finally:
            ui_style.set_font_size(10)
            ui_style.apply_style(root)

    @_needs_display
    def test_janela_sobre(self, root):
        import app as app_mod

        root.destroy()
        with tempfile.TemporaryDirectory() as d:
            settings = Path(d) / "config.json"
            with mock.patch.object(ui_style, "_settings_path", return_value=settings), \
                 mock.patch.object(app_mod, "SETTINGS", settings):
                ui_style.set_theme_name("light")
                a = app_mod.App()
                try:
                    app_mod.show_about(a)
                    about = [w for w in a.winfo_children()
                             if isinstance(w, app_mod.AboutWindow)]
                    self.assertEqual(len(about), 1)
                    win = about[0]
                    self.assertEqual(win.title(), "Sobre o Configurador do Modem")
                    texts = []

                    def walk(w):
                        for c in w.winfo_children():
                            if isinstance(c, ttk.Label) or isinstance(c, tk.Label):
                                texts.append(c.cget("text"))
                            walk(c)
                    walk(win)
                    joined = "\n".join(texts)
                    self.assertIn(app_mod.__version__, joined)
                    self.assertIn("Paulo Sérgio dos Santos Fontes", joined)
                    self.assertIn("Muse IA", joined)
                    self.assertIn("Python + Tkinter", joined)
                    self.assertIn("sua própria rede", joined)
                finally:
                    a._on_close()


if __name__ == "__main__":
    unittest.main()
