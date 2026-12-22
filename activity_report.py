"""Relatório geral de atividades do Configurador de Modem.

Junta num só lugar tudo o que o programa já registra em arquivos
separados: o histórico de alterações (history_log.py, historico.json)
e o histórico de aparelhos (devices.py, devices.json). As execuções
de agendamento já caem no histórico via log_event("Agendamento", ...),
então entram junto com as alterações.

As funções puras (collect/filter/build/csv) não tocam em arquivos nem
em janelas: recebem os dados já carregados. A janela recebe a lista
pronta e só filtra e exporta — quem chama (app.py) carrega os dados
com history_log.load_events() e devices.load_history().

NUNCA mostra senha: detalhes com "senha: ..." ou "password=..." são
mascarados antes de virar texto, e o relatório não inclui IP WAN,
chave de Wi-Fi nem número de série.
"""
import csv
import html
import io
import re
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox, ttk

import ui_style

# Tipos de atividade. "outro" é o resto (eventos que não se encaixam).
KINDS = ("alteração", "aparelho novo", "agendamento", "backup", "outro")
KIND_LABELS = {
    "alteração": "Alteração",
    "aparelho novo": "Aparelho novo",
    "agendamento": "Agendamento",
    "backup": "Backup",
    "outro": "Outro",
}
# Rótulos do filtro de período -> dias (None = tudo).
PERIODS = ("Hoje", "Últimos 7 dias", "Últimos 30 dias", "Tudo")

# Mesmo padrão de history_log._mask: "senha: segredo" vira "senha: ***".
_SENSITIVE_RE = re.compile(
    r"""(?i)((?:senha|password|passwd|pass|psk|key)\s*[:=]\s*['"]?)[^,'"\s]+""")


def _mask_sensitive(text):
    """Mascara valores de senha num texto livre. '' se vazio."""
    if not text:
        return ""
    return _SENSITIVE_RE.sub(r"\1***", str(text))


def _parse_when(value):
    """Converte um horário em datetime com fuso local. None se inválido.

    Aceita datetime, ISO ("2026-12-22T07:30:00-03:00", o formato do
    history_log) e "AAAA-MM-DD HH:MM" (o formato do devices.json).
    Horário sem fuso é tratado como horário local.
    """
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            dt = None
            for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S",
                        "%d/%m/%Y %H:%M"):
                try:
                    dt = datetime.strptime(value, fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                return None
    else:
        return None
    return dt if dt.tzinfo is not None else dt.astimezone()


def _classify_history(action, detail=""):
    """Tipo de um evento do histórico, pela ação (e pelo detalhe)."""
    text = f"{action or ''} {detail or ''}".lower()
    if "agendamento" in text:
        return "agendamento"
    if "backup" in text or "desfazer" in text:
        return "backup"
    if any(word in text for word in (
            "salvar", "trocar", "reiniciar", "bloquear", "desbloquear",
            "restaurar", "alterar", "configurar", "senha")):
        return "alteração"
    return "outro"


def _fmt_when(when):
    return when.strftime("%d/%m/%Y %H:%M")


def collect_activities(history_events, devices_history, since=None):
    """Junta histórico + aparelhos novos numa lista única de atividades.

    history_events: lista de dicts como os de history_log.load_events()
    ({"time": iso, "action": ..., "detail": ...}).
    devices_history: dict como o de devices.load_history()
    ({mac: {"first": "AAAA-MM-DD HH:MM", "apelido": ..., ...}}).
    since: datetime ou None (None = tudo). Devolve lista de dicts
    {"when": datetime, "kind": ..., "summary": ...}, do mais recente
    para o mais antigo.
    """
    since = _parse_when(since) if since is not None else None
    out = []
    for e in history_events or []:
        if not isinstance(e, dict):
            continue
        when = _parse_when(e.get("time"))
        if when is None:
            continue
        if since is not None and when < since:
            continue
        action = str(e.get("action", "")).strip()
        detail = _mask_sensitive(e.get("detail", ""))
        summary = f"{action}: {detail}" if detail else action
        out.append({"when": when,
                    "kind": _classify_history(action, detail),
                    "summary": summary})
    for mac, entry in (devices_history or {}).items():
        if not isinstance(entry, dict):
            continue
        when = _parse_when(entry.get("first"))
        if when is None:
            continue
        if since is not None and when < since:
            continue
        name = str(entry.get("apelido", "")).strip() or str(mac)
        summary = f"Aparelho novo na rede: {name}"
        if name != str(mac):
            summary += f" (MAC {mac})"
        out.append({"when": when, "kind": "aparelho novo",
                    "summary": _mask_sensitive(summary)})
    out.sort(key=lambda a: a["when"], reverse=True)
    return out


def filter_activities(activities, kind=None, since=None):
    """Filtra por tipo (None = todos) e por período (None = tudo)."""
    since = _parse_when(since) if since is not None else None
    return [a for a in (activities or [])
            if (kind is None or a["kind"] == kind)
            and (since is None or a["when"] >= since)]


def _counts(activities):
    counts = {k: 0 for k in KINDS}
    for a in activities:
        counts[a["kind"]] = counts.get(a["kind"], 0) + 1
    return counts


def build_activities_html(activities, title="Relatório geral de atividades"):
    """HTML completo do relatório, com todos os valores escapados."""
    activities = list(activities or [])
    counts = _counts(activities)
    summary = " · ".join(
        f"{KIND_LABELS[k]}: {counts[k]}" for k in KINDS)
    parts = [f"<h1>{html.escape(title)}</h1>",
             f"<p>Gerado em {datetime.now().astimezone().strftime('%d/%m/%Y %H:%M')}.</p>",
             f"<p><b>Total: {len(activities)} atividade(s).</b> {html.escape(summary)}</p>"]
    if not activities:
        parts.append("<p><i>Nenhuma atividade registrada neste período.</i></p>")
    else:
        rows = "".join(
            "<tr><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html.escape(_fmt_when(a["when"])),
                html.escape(KIND_LABELS.get(a["kind"], a["kind"])),
                html.escape(a["summary"]))
            for a in activities)
        parts.append(
            "<table><tr><th>Data/Hora</th><th>Tipo</th><th>Atividade</th></tr>"
            f"{rows}</table>")
    css = ("body{font-family:Segoe UI,sans-serif;margin:32px;color:#1e293b}h1{color:#2563eb}"
           "table{border-collapse:collapse}th,td{border:1px solid #dbe2ea;padding:6px 10px;text-align:left}"
           "th{background:#2563eb;color:#fff}tr:nth-child(even){background:#f1f5f9}")
    return ("<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title><style>{css}</style></head>"
            f"<body>{''.join(parts)}</body></html>")


def activities_to_csv(activities):
    """Texto CSV (separador ';'): cabeçalho + uma linha por atividade."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\n")
    w.writerow(["data_hora", "tipo", "atividade"])
    for a in activities or []:
        w.writerow([_fmt_when(a["when"]),
                    KIND_LABELS.get(a["kind"], a["kind"]),
                    a["summary"]])
    return buf.getvalue()


class ActivityReportWindow(tk.Toplevel):
    """Janela do relatório geral de atividades.

    Recebe a lista já carregada (como a de collect_activities) — NÃO
    lê arquivos sozinha. Quem chama passa os dados; o app.py carrega
    com history_log.load_events() e devices.load_history().
    """

    def __init__(self, master, activities):
        super().__init__(master)
        self.title("Relatório geral de atividades")
        self.geometry("760x480")
        ui_style.apply_style(self)
        self._all = list(activities or [])

        filters = ttk.Frame(self, padding=(8, 8, 8, 0))
        filters.pack(fill="x")
        ttk.Label(filters, text="Período:").pack(side="left")
        self._period = tk.StringVar(value="Tudo")
        ttk.Combobox(filters, textvariable=self._period, width=16,
                     values=list(PERIODS), state="readonly").pack(
                         side="left", padx=(4, 12))
        ttk.Label(filters, text="Tipo:").pack(side="left")
        self._kind = tk.StringVar(value="Todos")
        ttk.Combobox(filters, textvariable=self._kind, width=16,
                     values=["Todos", "Alterações", "Aparelhos novos",
                             "Agendamentos", "Backups", "Outros"],
                     state="readonly").pack(side="left", padx=(4, 0))
        self._period.trace_add("write", lambda *_: self._refresh())
        self._kind.trace_add("write", lambda *_: self._refresh())

        pal = ui_style.palette()
        self._counts = ttk.Label(self, padding=(8, 4, 8, 0))
        self._counts.pack(fill="x")
        self._empty = tk.Label(
            self, text="Nenhuma atividade registrada neste período.",
            foreground=pal.get("secondary", "#666"))
        cols = ("quando", "tipo", "atividade")
        self.tree = ttk.Treeview(self, columns=cols, show="headings")
        for c, t, w in (("quando", "Data/Hora", 130),
                        ("tipo", "Tipo", 120),
                        ("atividade", "Atividade", 480)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=8, pady=(4, 4))
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Exportar HTML",
                   command=self._export_html).pack(side="left")
        ttk.Button(bar, text="Exportar CSV",
                   command=self._export_csv).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Fechar",
                   command=self.destroy).pack(side="right")
        self._refresh()

    def _filtered(self):
        now = datetime.now().astimezone()
        period = self._period.get()
        if period == "Hoje":
            since = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "Últimos 7 dias":
            since = now - timedelta(days=7)
        elif period == "Últimos 30 dias":
            since = now - timedelta(days=30)
        else:
            since = None
        kind_map = {"Todos": None, "Alterações": "alteração",
                    "Aparelhos novos": "aparelho novo",
                    "Agendamentos": "agendamento", "Backups": "backup",
                    "Outros": "outro"}
        return filter_activities(self._all, kind=kind_map[self._kind.get()],
                                 since=since)

    def _refresh(self):
        shown = self._filtered()
        counts = _counts(shown)
        self._counts.config(
            text=(f"Total: {len(shown)} atividade(s)  ·  "
                  + "  ·  ".join(f"{KIND_LABELS[k]}: {counts[k]}"
                                 for k in KINDS)))
        self.tree.delete(*self.tree.get_children())
        for a in shown:
            self.tree.insert("", "end", values=(
                _fmt_when(a["when"]),
                KIND_LABELS.get(a["kind"], a["kind"]), a["summary"]))
        if shown:
            self._empty.pack_forget()
        else:
            self._empty.pack(padx=8, pady=(0, 8))

    def _export_html(self):
        path = filedialog.asksaveasfilename(
            title="Salvar relatório em HTML",
            defaultextension=".html",
            filetypes=[("Página HTML", "*.html"), ("Todos os arquivos", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(build_activities_html(self._filtered()))
        except OSError as e:
            messagebox.showerror("Erro ao salvar",
                                 f"Não consegui gravar o relatório:\n{e}")
            return
        messagebox.showinfo("Relatório salvo", f"Relatório salvo em:\n{path}")

    def _export_csv(self):
        path = filedialog.asksaveasfilename(
            title="Salvar relatório em CSV",
            defaultextension=".csv",
            filetypes=[("CSV (separado por ;)", "*.csv"),
                       ("Todos os arquivos", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write(activities_to_csv(self._filtered()))
        except OSError as e:
            messagebox.showerror("Erro ao salvar",
                                 f"Não consegui gravar o relatório:\n{e}")
            return
        messagebox.showinfo("Relatório salvo", f"Relatório salvo em:\n{path}")
