"""Gerenciador de backups: lista os arquivos, restaura, exclui, abre a pasta."""
import json
import os
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import ui_style


def _mtime(p):
    """Data de modificação, ou 0 se o arquivo sumiu no meio da listagem."""
    try:
        return p.stat().st_mtime
    except OSError:
        return 0


def list_backups(folder):
    """[(caminho, quando, pagina, formulario, n_campos)] do mais novo ao mais antigo."""
    rows = []
    for p in sorted(Path(folder).glob("*.json"), key=_mtime, reverse=True):
        try:
            when = time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(_mtime(p)))
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # arquivo ilegível ou corrompido: pula, não quebra a janela
        if isinstance(data, dict) and isinstance(data.get("valores_originais"), dict):
            fi = data.get("formulario")
            # "formulario" pode vir não-inteiro se o arquivo foi editado à mão
            form = "todos" if fi is None else (fi + 1 if isinstance(fi, int) else "?")
            rows.append((p, when, data.get("pagina", "?"), form,
                         len(data["valores_originais"])))
        elif isinstance(data, list):  # Intelbras
            rows.append((p, when, "Wi-Fi (Intelbras)", "-", len(data)))
    return rows


def latest_for_page(folder, page):
    """Backup mais recente de uma página (ou None)."""
    return next((r[0] for r in list_backups(folder) if r[2] == page), None)


class BackupManager(tk.Toplevel):
    def __init__(self, master, app, folder):
        super().__init__(master)
        self.app, self.folder = app, Path(folder)
        self.title("Backups")
        self.geometry("760x420")
        ui_style.apply_style(self)
        ttk.Label(self, text="Cada alteração salva gera um backup dos valores anteriores "
                  "(senhas nunca são guardadas).", style="Muted.TLabel").pack(anchor="w", padx=10, pady=(10, 4))
        wrap = ttk.Frame(self)
        wrap.pack(fill="both", expand=True, padx=10)
        cols = (("quando", "Data", 150), ("pagina", "Página", 300), ("form", "Formulário", 80), ("n", "Campos", 70))
        self.tree = ttk.Treeview(wrap, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for c, t, w in cols:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda _e: self.restore())
        bar = ttk.Frame(self, padding=10)
        bar.pack(fill="x")
        ttk.Button(bar, text="Restaurar selecionado", command=self.restore, style="Accent.TButton").pack(side="left")
        ttk.Button(bar, text="Excluir", command=self.delete).pack(side="left", padx=6)
        ttk.Button(bar, text="Abrir pasta", command=self.open_folder).pack(side="left")
        ttk.Button(bar, text="Fechar", command=self.destroy).pack(side="right")
        self.paths = {}
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        self.paths.clear()
        for p, when, page, form, n in list_backups(self.folder):
            self.paths[self.tree.insert("", "end", values=(when, page, form, n))] = p

    def _sel(self):
        s = self.tree.selection()
        return self.paths.get(s[0]) if s else None

    def restore(self):
        p = self._sel()
        if p:
            self.app.restore_backup(str(p))

    def delete(self):
        p = self._sel()
        if p and messagebox.askyesno("Excluir backup", f"Excluir {p.name}?", parent=self):
            try:
                p.unlink()
            except OSError as e:
                messagebox.showerror("Excluir", str(e), parent=self)
            self.refresh()

    def open_folder(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(self.folder)  # noqa: S606
