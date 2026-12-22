"""Mapa gráfico da rede local (v1.8.0).

Desenha o modem no centro e os aparelhos ao redor, com uma cor por tipo.
A janela recebe os aparelhos já escaneados (a lista que `netscan.enrich`
devolve) e o IP do modem; o botão "Atualizar" refaz a varredura.

Nada aqui inventa dados: sem nome, mostra o IP; fabricante e tipo são
os que `netscan`/`devices` já calcularam. Nenhuma senha passa por aqui.
"""
import logging
import math
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import devices
import netscan
import ui_style

logger = logging.getLogger(__name__)

NODE_R = 24          # raio do círculo de cada aparelho
MODEM_R = 34         # raio do círculo do modem
_MARGIN = 70         # folga entre o círculo externo e a borda do canvas
_SINGLE_RING_MAX = 8  # até 8 aparelhos cabem num círculo só

# Cor por tipo. Cores saturadas, legíveis nos dois temas (claro e escuro).
TYPE_COLORS = {
    "roteador/modem": "#2563eb",   # azul
    "celular/tablet": "#16a34a",   # verde
    "celular/pc": "#16a34a",       # verde
    "computador": "#7c3aed",       # roxo
    "tv/streaming": "#ea580c",     # laranja
    "impressora": "#0891b2",       # ciano
    "câmera": "#dc2626",           # vermelho
    "videogame": "#db2777",        # rosa
    "placa (raspberry pi)": "#65a30d",  # verde-limão
    "apple": "#475569",            # cinza-ardósia
}
OTHER_COLOR = "#64748b"            # cinza: tipo desconhecido ou sem tipo


def color_for_type(tipo):
    """Cor do nó para um tipo de aparelho (a cor de "outro" se não conhecer)."""
    key = (tipo or "").strip().lower()
    if key in TYPE_COLORS:
        return TYPE_COLORS[key]
    if "videogame" in key or "video game" in key or "console" in key:
        return TYPE_COLORS["videogame"]
    if "raspberry" in key or "placa" in key:
        return TYPE_COLORS["placa (raspberry pi)"]
    return OTHER_COLOR


def _display_name(dev):
    """Nome a mostrar no mapa: apelido, nome, ou o IP se não houver nome."""
    return (dev.get("apelido") or "").strip() or (dev.get("nome") or "").strip() \
        or (dev.get("ip") or "")


def compute_layout(devices_list, width, height):
    """Posição de cada aparelho no canvas (modem no centro).

    `devices_list`: lista de dicts (os de `netscan.enrich`, com ip, mac,
    nome, tipo...). `width`/`height`: tamanho do canvas em pixels.
    Devolve uma lista de dicts com x, y, ip, mac, nome, tipo (mais
    fabricante, apelido, primeira e última vez visto, para o popup).
    Sem Tkinter — testável sem display.

    Até 8 aparelhos vão num círculo só; mais que isso, dois círculos
    (o de dentro com até 8, o de fora com o resto, deslocado para os
    nós não ficarem alinhados em radial).
    """
    cx, cy = width / 2.0, height / 2.0
    n = len(devices_list)
    if n == 0:
        return []
    max_r = max(60.0, min(width, height) / 2.0 - _MARGIN)
    if n <= _SINGLE_RING_MAX:
        rings = [(max_r, devices_list, 0.0)]
    else:
        inner = devices_list[:_SINGLE_RING_MAX]
        outer = devices_list[_SINGLE_RING_MAX:]
        rings = [(max_r * 0.55, inner, 0.0), (max_r, outer, math.pi / max(len(outer), 1))]
    nodes = []
    for radius, group, offset in rings:
        count = len(group)
        for i, dev in enumerate(group):
            angle = -math.pi / 2 + offset + 2 * math.pi * i / count
            nodes.append({
                "x": round(cx + radius * math.cos(angle)),
                "y": round(cy + radius * math.sin(angle)),
                "ip": dev.get("ip", ""),
                "mac": dev.get("mac", ""),
                "nome": _display_name(dev),
                "tipo": dev.get("tipo", "") or "",
                "fabricante": dev.get("fabricante", "") or "",
                "apelido": (dev.get("apelido") or "").strip(),
                "primeira": dev.get("primeira", "") or "",
                "ultima": dev.get("ultima", "") or "",
            })
    return nodes


class NetworkMapWindow(tk.Toplevel):
    """Janela do mapa gráfico da rede: modem no centro, aparelhos ao redor."""

    def __init__(self, master, devices_list=None, modem_ip="", gateway=""):
        super().__init__(master)
        self.title("Mapa da rede")
        self.geometry("900x640")
        self.minsize(700, 480)
        ui_style.apply_style(self)
        self.modem_ip = (modem_ip or "").strip()
        self.gateway = (gateway or "").strip() or self.modem_ip
        # O modem já é o nó do centro: o aparelho com o IP dele não
        # entra na lista, senão apareceria duas vezes no mapa.
        self.devices_list = self._without_modem(devices_list or [])
        self.history = devices.load_history()
        self._queue = queue.Queue()
        self._stop = threading.Event()
        # Quando o programa fecha, o Tk destrói as janelas filhas sem chamar _close:
        # o <Destroy> garante que a varredura em andamento receba o sinal de parada.
        self.bind("<Destroy>", lambda e: self._stop.set() if e.widget is self else None)
        self._running = False
        self._poll_job = None
        self._nodes = []       # resultado de compute_layout
        self._node_items = {}  # id do item do canvas -> índice em _nodes

        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        self.btn_refresh = ttk.Button(top, text="Atualizar", command=self.start,
                                      style="Accent.TButton")
        self.btn_refresh.pack(side="left")
        ttk.Button(top, text="Fechar", command=self._close).pack(side="left", padx=(6, 0))
        self.info = ttk.Label(top, text="", style="Muted.TLabel")
        self.info.pack(side="left", padx=12)

        pal = ui_style.palette()
        self.canvas = tk.Canvas(self, background=pal["surface"],
                                highlightthickness=1, highlightbackground=pal["border"])
        self.canvas.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.canvas.bind("<Configure>", self._on_resize)

        legend = ttk.Frame(self, padding=(8, 0, 8, 8))
        legend.pack(fill="x")
        ttk.Label(legend, text="Legenda:", style="Muted.TLabel").pack(side="left")
        for tipo, cor in (("Modem", TYPE_COLORS["roteador/modem"]),
                          ("Celular", TYPE_COLORS["celular/tablet"]),
                          ("Computador", TYPE_COLORS["computador"]),
                          ("TV", TYPE_COLORS["tv/streaming"]),
                          ("Impressora", TYPE_COLORS["impressora"]),
                          ("Câmera", TYPE_COLORS["câmera"]),
                          ("Videogame", TYPE_COLORS["videogame"]),
                          ("Outro", OTHER_COLOR)):
            sw = tk.Frame(legend, background=cor, width=12, height=12)
            sw.pack(side="left", padx=(10, 3))
            ttk.Label(legend, text=tipo).pack(side="left")
        self.protocol("WM_DELETE_WINDOW", self._close)
        if self.devices_list:
            self._draw()
        else:
            self.start()

    # ---------- desenho ----------
    def _on_resize(self, _event):
        """Redesenha com o tamanho novo do canvas (sem travar a interface)."""
        if self._poll_job is not None:
            return
        self._poll_job = self.after(150, self._redraw_after_resize)

    def _redraw_after_resize(self):
        self._poll_job = None
        self._draw()

    def _draw(self):
        """Desenha modem, linhas, nós e a mensagem de lista vazia."""
        if not self.winfo_exists():
            return
        pal = ui_style.palette()
        self.canvas.delete("all")
        self._node_items = {}
        w = max(self.canvas.winfo_width(), 200)
        h = max(self.canvas.winfo_height(), 200)
        cx, cy = w / 2.0, h / 2.0
        self._nodes = compute_layout(self.devices_list, w, h)
        # Linhas do modem até cada aparelho (primeiro, para ficarem atrás).
        for node in self._nodes:
            self.canvas.create_line(cx, cy, node["x"], node["y"],
                                    fill=pal["border"], width=1)
        # Modem no centro.
        self.canvas.create_oval(cx - MODEM_R, cy - MODEM_R, cx + MODEM_R, cy + MODEM_R,
                                fill=TYPE_COLORS["roteador/modem"], outline="white",
                                width=2, tags=("modem",))
        self.canvas.create_text(cx, cy, text="Modem", fill="white",
                                font=ui_style._font(11, bold=True), tags=("modem",))
        # O IP fica ABAIXO do círculo (antes ficava dentro e o texto
        # "192.168.15.1" era mais largo que o círculo, saindo cortado).
        self.canvas.create_text(cx, cy + MODEM_R + 12,
                                text=self.modem_ip or "modem",
                                fill=pal["text"], font=ui_style._font(8), tags=("modem",))
        # Aparelhos.
        for i, node in enumerate(self._nodes):
            x, y = node["x"], node["y"]
            cor = color_for_type(node["tipo"])
            tag = f"node:{i}"
            self.canvas.create_oval(x - NODE_R, y - NODE_R, x + NODE_R, y + NODE_R,
                                    fill=cor, outline="white", width=2, tags=(tag,))
            self.canvas.create_text(x, y, text="●", fill="white",
                                    font=ui_style._font(14), tags=(tag,))
            self.canvas.create_text(x, y + NODE_R + 12, text=node["nome"],
                                    fill=pal["text"], font=ui_style._font(9), tags=(tag,))
            self.canvas.create_text(x, y + NODE_R + 26, text=node["ip"],
                                    fill=pal["muted"], font=ui_style._font(8), tags=(tag,))
            for item in self.canvas.find_withtag(tag):
                self._node_items[item] = i
        self.canvas.tag_bind("node", "<Button-1>", self._on_node_click)
        if not self._nodes:
            self.canvas.create_text(cx, cy + MODEM_R + 30,
                                    text="Nenhum aparelho encontrado — clique em Atualizar",
                                    fill=pal["muted"], font=ui_style._font(10))
        self.info.config(text=f"{len(self._nodes)} aparelho(s) na rede.")

    def _on_node_click(self, event):
        """Clique num nó: popup com os detalhes do aparelho."""
        item = self.canvas.find_closest(event.x, event.y)
        if not item:
            return
        idx = self._node_items.get(item[0])
        if idx is None:
            return
        self.show_details(self._nodes[idx])

    def show_details(self, node):
        """Janela com os detalhes de um aparelho (nunca mostra senha)."""
        win = tk.Toplevel(self)
        win.title(node["nome"] or node["ip"])
        win.geometry("360x300")
        win.resizable(False, False)
        ui_style.apply_style(win)
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        rows = [
            ("Nome", node["nome"] or node["ip"]),
            ("IP", node["ip"]),
            ("MAC", node["mac"] or "—"),
            ("Fabricante", node["fabricante"] or "—"),
            ("Tipo", node["tipo"] or "—"),
            ("Apelido", node["apelido"] or "—"),
            ("Visto pela 1ª vez", node["primeira"] or "—"),
            ("Visto por último", node["ultima"] or "—"),
        ]
        for r, (label, value) in enumerate(rows):
            ttk.Label(frame, text=label + ":", style="Muted.TLabel").grid(
                row=r, column=0, sticky="w", pady=2)
            ttk.Label(frame, text=value).grid(row=r, column=1, sticky="w",
                                             padx=(8, 0), pady=2)
        ttk.Button(frame, text="Fechar", command=win.destroy).grid(
            row=len(rows), column=0, columnspan=2, pady=(14, 0))

    # ---------- varredura (mesmo padrão da NetworkWindow) ----------
    def _without_modem(self, rows):
        """Tira da lista o aparelho com o IP do modem (ele é o centro)."""
        if not self.modem_ip:
            return list(rows or [])
        return [d for d in (rows or [])
                if str((d or {}).get("ip", "")).strip() != self.modem_ip]

    def start(self):
        """Refaz a varredura numa thread; a interface nunca trava."""
        if self._running:
            return
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._stop.clear()
        self._running = True
        self.btn_refresh.config(state="disabled")
        self.info.config(text="Procurando aparelhos...")

        def work():
            try:
                raw = netscan.scan(stop=self._stop)
                res = netscan.enrich(raw, self.gateway, self.history, self._stop)
                self._queue.put(("result", res, None))
            except RuntimeError as e:
                if netscan.shutting_down(self._stop, e):
                    return  # o programa está fechando: sem aviso nem erro no log
                logger.exception("Falha na varredura do mapa")
                self._queue.put(("result", [], e))
            except Exception as e:  # noqa: BLE001
                logger.exception("Falha na varredura do mapa")
                self._queue.put(("result", [], e))
        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._poll)

    def _poll(self):
        """Só o loop principal consome a fila (after): nada de Tk na thread."""
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            while True:
                kind, *data = self._queue.get_nowait()
                if kind == "result":
                    res, err = data
                    self._running = False
                    self._show(res, err)
        except queue.Empty:
            pass
        if self._running:
            self.after(100, self._poll)

    def _show(self, rows, err):
        if not self.winfo_exists():
            return
        self.btn_refresh.config(state="normal")
        if err:
            self.info.config(text=f"Erro: {err}")
            messagebox.showerror("Mapa da rede", f"Não foi possível procurar: {err}",
                                 parent=self)
            return
        self.devices_list = self._without_modem(rows)
        self._draw()

    def _close(self):
        self._stop.set()
        self.destroy()
