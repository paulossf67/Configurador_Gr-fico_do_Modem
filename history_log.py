"""Histórico de alterações feitas no modem pelo programa.

Guarda em historico.json na pasta de dados do usuário
(profiles.user_data_dir()): data/hora local, ação e detalhe.
NUNCA grava senha: valores de senha são mascarados antes de gravar.

Usado por app.py (salvar, agendamentos, bloqueio), simple_mode.py
(troca de senha) e schedule.py (runner sem janela).
"""
import json
import logging
import re
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

import ui_style

logger = logging.getLogger(__name__)

_MAX_EVENTS = 500  # o arquivo não cresce sem fim; os mais antigos saem

# Nomes de campo que indicam senha (o valor vira "***").
_SENSITIVE = ("pass", "key", "psk", "senha")


def _mask(detail):
    """Mascara valores de senha num texto livre.

    Cobre os formatos que o programa mesmo gera: "senha: segredo",
    "password=segredo", "nova senha 'segredo'" e "psk: segredo".
    Qualquer coisa que não bata no padrão passa como está — por isso
    os chamadores NUNCA devem pôr a senha no detalhe em primeiro lugar.
    """
    if not detail:
        return ""
    detail = re.sub(
        r"""(?i)((?:senha|password|passwd|pass|psk|key)\s*[:=]\s*['"]?)[^,'"\s]+""",
        r"\1***", detail)
    return detail


def history_path():
    from profiles import user_data_dir

    return Path(user_data_dir()) / "historico.json"


def log_event(action, detail="", path=None):
    """Acrescenta um evento ao histórico. Nunca levanta exceção:
    se não conseguir gravar, só registra no log e segue."""
    path = Path(path) if path else history_path()
    try:
        events = _read(path)
        # seq: ordem de gravação. Vários eventos no mesmo segundo teriam
        # o mesmo horário; sem o seq, a ordem viraria a de gravação.
        seq = max((int(e.get("seq", 0)) for e in events if isinstance(e, dict)),
                  default=0) + 1
        events.append({
            "seq": seq,
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "action": str(action),
            "detail": _mask(str(detail)),
        })
        events = events[-_MAX_EVENTS:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(events, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    except OSError as e:
        logger.warning("Não foi possível gravar o histórico em %s: %s", path, e)


def _read(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def load_events(limit=200, path=None):
    """Eventos mais recentes primeiro (o mais novo no topo)."""
    path = Path(path) if path else history_path()
    events = [e for e in _read(path)
              if isinstance(e, dict) and e.get("time") and e.get("action")]
    # Mais recente primeiro: pelo seq (ordem de gravação); arquivos
    # antigos sem seq caem para o horário.
    events.sort(key=lambda e: (int(e.get("seq", 0)), e["time"]), reverse=True)
    return events[:limit]


def clear_events(path=None):
    """Apaga o histórico. Não levanta exceção se não conseguir."""
    path = Path(path) if path else history_path()
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        logger.warning("Não foi possível apagar o histórico em %s: %s", path, e)


def _format_time(iso):
    """'2026-12-22T07:30:00-03:00' -> '22/12/2026 07:30'."""
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso


class HistoryWindow(tk.Toplevel):
    """Janela que lista o histórico de alterações."""

    def __init__(self, master):
        super().__init__(master)
        self.title("Histórico de alterações")
        self.geometry("680x420")
        ui_style.apply_style(self)
        cols = ("quando", "acao", "detalhe")
        self.tree = ttk.Treeview(self, columns=cols, show="headings")
        for c, t, w in (("quando", "Data e hora", 130),
                        ("acao", "Ação", 170),
                        ("detalhe", "Detalhe", 350)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Limpar histórico", command=self._clear).pack(side="left")
        ttk.Button(bar, text="Fechar", command=self.destroy).pack(side="right")
        ttk.Label(self, foreground="#666", wraplength=640, text=(
            "Mostra o que o programa alterou no modem. Senhas nunca são "
            "gravadas aqui."
        )).pack(padx=8, pady=(0, 8))
        self._refresh()

    def _refresh(self):
        self.tree.delete(*self.tree.get_children())
        for e in load_events():
            self.tree.insert("", "end", values=(
                _format_time(e["time"]), e["action"], e.get("detail", "")))

    def _clear(self):
        if not messagebox.askyesno("Limpar histórico",
                                   "Apagar todo o histórico de alterações?"):
            return
        clear_events()
        self._refresh()
