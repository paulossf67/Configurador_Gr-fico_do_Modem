"""Histórico de velocidade com gráfico.

Cada teste de velocidade feito no diagnóstico é guardado em
velocidade_historico.json na pasta de dados do usuário
(profiles.user_data_dir()): data/hora local, download, upload e
latência. Guarda no máximo as últimas 500 medições ou 90 dias,
o que for menor — o arquivo não cresce sem fim.

NUNCA inventa valores: sem medição não há ponto no gráfico.
Só guarda números; nada do modem nem do usuário vai para o arquivo.
"""
import json
import logging
import threading
import tkinter as tk
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tkinter import messagebox, ttk

import speedtest
import ui_style

logger = logging.getLogger(__name__)

_MAX_POINTS = 500   # no máximo as últimas 500 medições
_MAX_DAYS = 90      # e no máximo os últimos 90 dias

# Cores das linhas do gráfico (as mesmas do mapa de rede: azul e verde).
_DOWNLOAD_COLOR = {"light": "#2563eb", "dark": "#3b82f6"}
_UPLOAD_COLOR = {"light": "#16a34a", "dark": "#22c55e"}

_PERIODS = (("7 dias", 7), ("30 dias", 30), ("90 dias", 90), ("Tudo", None))


def history_path(path=None):
    """Caminho do velocidade_historico.json (ou o path dado, nos testes)."""
    if path:
        return Path(path)
    from profiles import user_data_dir

    return Path(user_data_dir()) / "velocidade_historico.json"


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_time(value):
    """'2026-12-22T07:30:00-03:00' -> datetime com fuso; None se inválido."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when


def _valid(entry):
    """True se a entrada tem data e números válidos; devolve a normalizada."""
    if not isinstance(entry, dict):
        return None
    when = _parse_time(entry.get("time"))
    down = _to_float(entry.get("download"))
    up = _to_float(entry.get("upload"))
    if when is None or down is None or up is None or down < 0 or up < 0:
        return None
    lat = _to_float(entry.get("latency"))
    return {"time": when.isoformat(timespec="seconds"),
            "download": round(down, 1), "upload": round(up, 1),
            "latency": int(lat) if lat is not None and lat >= 0 else None}


def prune_history(history, now=None):
    """Aplica o limite: no máximo as últimas 500 e só os últimos 90 dias.

    Devolve a lista ordenada por data (a mais antiga primeiro).
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=_MAX_DAYS)
    kept = []
    for entry in history:
        ok = _valid(entry)
        if ok is None:
            continue
        if _parse_time(ok["time"]) < cutoff:
            continue
        kept.append(ok)
    kept.sort(key=lambda e: e["time"])
    return kept[-_MAX_POINTS:]


def load_history(path=None):
    """Medições ordenadas por data (a mais antiga primeiro).

    Arquivo inexistente ou corrompido devolve [] sem explodir.
    """
    try:
        data = json.loads(Path(history_path(path)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return prune_history(data)


def record_measurement(download_mbps, upload_mbps, latency_ms, when=None, path=None):
    """Grava uma medição no histórico. Nunca levanta exceção.

    Devolve o registro gravado, ou None se não conseguiu gravar.
    """
    p = history_path(path)
    try:
        when = when or datetime.now().astimezone()
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        record = {"time": when.isoformat(timespec="seconds"),
                  "download": round(float(download_mbps), 1),
                  "upload": round(float(upload_mbps), 1),
                  "latency": int(latency_ms) if latency_ms is not None else None}
        history = prune_history(load_history(p) + [record])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(history, ensure_ascii=False, indent=2),
                     encoding="utf-8")
        return record
    except (OSError, ValueError, TypeError) as e:
        logger.warning("Não foi possível gravar o histórico de velocidade em %s: %s", p, e)
        return None


def filter_history(history, days=None, now=None):
    """Medições dos últimos `days` dias (None = todas), por data."""
    if days is None:
        return list(history)
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    return [e for e in history if _parse_time(e["time"]) >= cutoff]


def stats(history, days=None, now=None):
    """Média, mínima e máxima de download/upload no período.

    Devolve {"n": int, "download": {"avg", "min", "max"},
    "upload": {...}, "latency_avg": float|None}. Sem medições,
    n é 0 e os valores são None — nunca inventa número.
    """
    data = filter_history(history, days, now)
    out = {"n": len(data), "download": {"avg": None, "min": None, "max": None},
           "upload": {"avg": None, "min": None, "max": None}, "latency_avg": None}
    if not data:
        return out
    for key in ("download", "upload"):
        vals = [e[key] for e in data]
        out[key] = {"avg": round(sum(vals) / len(vals), 1),
                    "min": min(vals), "max": max(vals)}
    lats = [e["latency"] for e in data if e.get("latency") is not None]
    if lats:
        out["latency_avg"] = round(sum(lats) / len(lats))
    return out


def clear_history(path=None):
    """Apaga o histórico. Não levanta exceção se não conseguir."""
    p = history_path(path)
    try:
        p.unlink(missing_ok=True)
    except OSError as e:
        logger.warning("Não foi possível apagar o histórico de velocidade em %s: %s", p, e)


def chart_points(history, width, height, pad=36):
    """Pontos do gráfico, sem Tkinter (testável).

    Devolve (download_pts, upload_pts, y_max, x_labels), onde os pontos
    são (x, y) em pixels e x_labels é [(x, "dd/mm"), ...]. Sem medições,
    devolve listas vazias e y_max 0.
    """
    if not history or width <= 2 * pad or height <= 2 * pad:
        return [], [], 0, []
    y_max = max(max(e["download"], e["upload"]) for e in history)
    y_max = max(10.0, (int(y_max / 10) + 1) * 10)  # teto redondo, mínimo 10
    n = len(history)
    xs = [pad + i * (width - 2 * pad) / (n - 1) for i in range(n)] if n > 1 else [width / 2]
    plot_h = height - 2 * pad

    def _pts(key):
        return [(x, height - pad - (e[key] / y_max) * plot_h)
                for x, e in zip(xs, history)]

    labels = []
    if n == 1:
        labels = [(xs[0], _parse_time(history[0]["time"]).strftime("%d/%m"))]
    else:
        for i in (0, n // 2, n - 1):
            labels.append((xs[i], _parse_time(history[i]["time"]).strftime("%d/%m")))
    return _pts("download"), _pts("upload"), y_max, labels


class SpeedHistoryWindow(tk.Toplevel):
    """Janela do histórico de velocidade com gráfico."""

    def __init__(self, master, app=None):
        super().__init__(master)
        self.app = app
        self.title("Histórico de velocidade")
        self.geometry("760x560")
        ui_style.apply_style(self)
        self._period = tk.StringVar(value="30 dias")
        self._history = load_history()
        self._measuring = False

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(10, 4))
        ttk.Label(top, text="Período:", style="White.TLabel").pack(side="left")
        self._combo = ttk.Combobox(top, textvariable=self._period, width=10,
                                   values=[name for name, _d in _PERIODS],
                                   state="readonly")
        self._combo.pack(side="left", padx=(6, 12))
        self._combo.bind("<<ComboboxSelected>>", lambda _e: self._redraw())
        self.b_measure = ttk.Button(top, text="Medir agora", command=self._measure,
                                    style="Accent.TButton")
        self.b_measure.pack(side="left", padx=(0, 6))
        ttk.Button(top, text="Limpar histórico", command=self._clear).pack(side="left")
        ttk.Button(top, text="Fechar", command=self.destroy).pack(side="right")

        self._summary = ttk.Label(self, text="", style="White.TLabel")
        self._summary.pack(fill="x", padx=10, pady=(0, 4))
        self.canvas = tk.Canvas(self, height=380, relief="flat",
                                highlightthickness=1,
                                highlightbackground=ui_style.palette()["border"])
        self.canvas.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.status = ttk.Label(self, text="", style="Status.TLabel")
        self.status.pack(fill="x", side="bottom")
        self._redraw()

    def _alive(self):
        try:
            return self.winfo_exists()
        except tk.TclError:
            return False

    def _days(self):
        return dict(_PERIODS)[self._period.get()]

    def _redraw(self):
        if not self._alive():
            return
        pal = ui_style.palette()
        dark = ui_style.is_dark()
        data = filter_history(self._history, self._days())
        st = stats(data)
        if st["n"]:
            d, u = st["download"], st["upload"]
            line1 = (f"{st['n']} medições  ·  Download: média {d['avg']} Mbps "
                     f"(mín {d['min']}, máx {d['max']})")
            line2 = (f"Upload: média {u['avg']} Mbps "
                     f"(mín {u['min']}, máx {u['max']})"
                     + (f"  ·  Latência média {st['latency_avg']} ms"
                        if st["latency_avg"] is not None else ""))
            self._summary.config(text=line1 + "\n" + line2)
        else:
            self._summary.config(text="Nenhuma medição neste período.")
        w = self.canvas.winfo_width() or 720
        h = self.canvas.winfo_height() or 380
        self.canvas.delete("all")
        self.canvas.config(background=pal["surface"])
        if not data:
            self.canvas.create_text(
                w // 2, h // 2,
                text="Nenhuma medição ainda — clique em Medir agora.",
                fill=pal["muted"], font=(ui_style.FONT, 12) if ui_style.FONT else ("", 12))
            return
        down_pts, up_pts, y_max, labels = chart_points(data, w, h)
        pad = 36
        grid = pal["border"]
        # Rótulos do eixo Y só com o número ("160" cabe nos 36 px do
        # recuo; "160 Mbps" saía cortado na borda esquerda).
        for frac, label in ((0, "0"), (0.5, f"{y_max / 2:.0f}"),
                            (1, f"{y_max:.0f}")):
            y = h - pad - frac * (h - 2 * pad)
            self.canvas.create_line(pad, y, w - pad, y, fill=grid)
            self.canvas.create_text(pad - 6, y, text=label, anchor="e",
                                    fill=pal["muted"])
        self.canvas.create_text(pad + 4, 10, text="Mbps", anchor="nw",
                                fill=pal["muted"])
        for x, label in labels:
            self.canvas.create_text(x, h - pad + 16, text=label,
                                    fill=pal["muted"])
        for pts, color in ((down_pts, _DOWNLOAD_COLOR["dark" if dark else "light"]),
                           (up_pts, _UPLOAD_COLOR["dark" if dark else "light"])):
            if len(pts) > 1:
                self.canvas.create_line(*[c for p in pts for c in p],
                                        fill=color, width=2, smooth=True)
            for x, y in pts:
                self.canvas.create_oval(x - 3, y - 3, x + 3, y + 3,
                                        fill=color, outline=color)
        lx, ly = w - pad - 170, 14
        self.canvas.create_line(lx, ly, lx + 18, ly,
                                fill=_DOWNLOAD_COLOR["dark" if dark else "light"], width=2)
        self.canvas.create_text(lx + 24, ly, text="Download", anchor="w",
                                fill=pal["text"])
        self.canvas.create_line(lx, ly + 18, lx + 18, ly + 18,
                                fill=_UPLOAD_COLOR["dark" if dark else "light"], width=2)
        self.canvas.create_text(lx + 24, ly + 18, text="Upload", anchor="w",
                                fill=pal["text"])

    def _measure(self):
        if self._measuring:
            return
        self._measuring = True
        self.b_measure.config(state="disabled")
        self.status.config(text="Medindo velocidade... (baixa e envia dados de teste)")

        def done(res, err):
            self._measuring = False
            if not self._alive():
                return
            self.b_measure.config(state="normal")
            if err:
                self.status.config(text=f"Falha na medição: {err}")
                return
            d, u, lat = res
            record_measurement(d, u, lat)
            self._history = load_history()
            self.status.config(
                text=f"Medição gravada: ↓ {d} Mbps   ↑ {u} Mbps   latência {lat} ms")
            self._redraw()

        if self.app is not None:
            self.app.run(speedtest.run, done)
        else:
            # Sem app: thread + fila + after() no loop principal
            # (a thread nunca chama after() direto, como no resto do programa).
            import queue
            q = queue.Queue()

            def target():
                try:
                    import speedtest
                    q.put((speedtest.run(), None))
                except Exception as e:  # noqa: BLE001
                    q.put((None, e))

            def poll():
                if not self._alive():
                    return
                try:
                    res, err = q.get_nowait()
                except queue.Empty:
                    self.after(100, poll)
                    return
                done(res, err)

            threading.Thread(target=target, daemon=True).start()
            self.after(100, poll)

    def _clear(self):
        if not messagebox.askyesno("Limpar histórico",
                                   "Apagar todo o histórico de velocidade?",
                                   parent=self):
            return
        clear_history()
        self._history = []
        self.status.config(text="Histórico apagado.")
        self._redraw()
