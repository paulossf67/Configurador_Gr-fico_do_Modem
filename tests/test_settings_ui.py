import os
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import backup  # noqa: E402
import settings_store  # noqa: E402
import settings_ui  # noqa: E402


class OpcoesTest(unittest.TestCase):
    def test_clamp_e_padroes(self):
        self.assertEqual(settings_ui.clamp("abc", 1, 10, 5), 5)
        self.assertEqual(settings_ui.clamp(99, 1, 10, 5), 10)
        self.assertEqual(settings_ui.get_option("scanner_auto_segundos", {}), 60)
        self.assertEqual(settings_ui.get_option("backups_manter", {"backups_manter": 7}), 7)

    def test_prune_mantem_os_mais_novos_e_so_mexe_nos_proprios(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for i in range(5):
                (d / f"2026010{i + 1}-000000-wifi-f1.json").write_text("{}")
            (d / "intelbras-wifi.json").write_text("[]")   # outro formato: não pode ser apagado
            self.assertEqual(backup.prune_backups(d, 2), 3)
            left = sorted(p.name for p in d.glob("*.json"))
            self.assertEqual(left, ["20260104-000000-wifi-f1.json", "20260105-000000-wifi-f1.json",
                                    "intelbras-wifi.json"])
            self.assertEqual(backup.prune_backups(d, 0), 0)   # 0 = guarda todos


class JanelaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(settings_store, "SETTINGS", Path(self.tmp.name) / "config.json")
        p.start()
        self.addCleanup(p.stop)
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("sem display")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = mock.Mock()
        self.app.status = tk.StringVar(master=self.root)
        patches = [mock.patch("settings_ui.ui_style.set_theme"),
                   mock.patch("settings_ui.messagebox.showinfo"),
                   mock.patch("settings_ui.messagebox.askyesno", return_value=True)]
        for q in patches:
            q.start()
            self.addCleanup(q.stop)

    def test_salvar_grava_tudo_e_aplica(self):
        win = settings_ui.SettingsWindow(self.root, self.app, version="9.9")
        win.dark.set(True)
        win.size.set(12)
        win.auto_s.set(30)
        win.keep.set(25)
        win.confirm.set(False)
        win.auto_update.set(True)
        win.alert_vars["repetir"].set(2)
        win.alert_vars["som"].set("Beep simples")
        win.apply()
        cfg = settings_store.load_settings()
        self.assertEqual((cfg["theme"], cfg["fonte"]), ("dark", 12))
        self.assertEqual((cfg["scanner_auto_segundos"], cfg["backups_manter"]), (30, 25))
        self.assertFalse(cfg["confirmar_antes_de_salvar"])
        self.assertTrue(cfg["verificar_atualizacao_ao_abrir"])
        self.assertEqual(cfg["alertas_novo_aparelho"]["som"], "simples")
        self.assertEqual(cfg["alertas_novo_aparelho"]["repetir"], 2)
        self.app._start_device_watcher.assert_called()

    def test_repositorio_invalido_nao_salva(self):
        win = settings_ui.SettingsWindow(self.root, self.app)
        win.repo.set("../x")
        with mock.patch("settings_ui.messagebox.showwarning") as warn:
            win.apply()
        warn.assert_called_once()
        self.assertEqual(settings_store.load_settings(), {})
        win.destroy()

    def test_restaurar_padroes_mantem_conexoes(self):
        settings_store.save_settings({"fonte": 15, "theme": "dark", "conexoes": [{"nome": "casa"}]})
        win = settings_ui.SettingsWindow(self.root, self.app)
        win.reset_defaults()
        cfg = settings_store.load_settings()
        self.assertNotIn("fonte", cfg)
        self.assertEqual(cfg["conexoes"], [{"nome": "casa"}])


if __name__ == "__main__":
    unittest.main()
