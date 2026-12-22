"""Janela "Procurar modem": acha o modem sozinho na rede.

Varre os endereços mais comuns (gateway da rede atual + os IPs dos
modems mais comuns), identifica cada um que responde pela assinatura
ou pelo fingerprint e deixa o usuário escolher qual usar. Não precisa
saber o IP nem o modelo do modem.

Segue o mesmo padrão da janela de aparelhos (netscan.NetworkWindow):
o trabalho roda numa thread e só enfileira resultados; a interface
só é tocada pelo loop principal, via after().
"""
import logging
import queue
import threading
import tkinter as tk
from tkinter import ttk

import ui_style
from modem import find_modems

logger = logging.getLogger(__name__)

_HOW = {
    "assinatura": "modelo identificado",
    "fingerprint": "modelo identificado",
    "respondeu": "respondeu, modelo não identificado",
}


class FindModemWindow(tk.Toplevel):
    def __init__(self, master, profiles, on_choose):
        super().__init__(master)
        self.title("Procurar modem")
        self.geometry("620x490")
        ui_style.apply_style(self)
        self.profiles = profiles
        self.on_choose = on_choose  # on_choose(host, profile)
        self._queue = queue.Queue()
        self._stop = threading.Event()
        self._running = False
        self._found = []

        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        self.btn = ttk.Button(top, text="Procurar de novo", command=self.start,
                              style="Accent.TButton")
        self.btn.pack(side="left")
        self.btn_stop = ttk.Button(top, text="Parar", command=self.stop_scan,
                                   state="disabled")
        self.btn_stop.pack(side="left", padx=(6, 0))
        self.info = ttk.Label(top, text="")
        self.info.pack(side="left", padx=10)

        cols = ("ip", "modelo", "como")
        self.tree = ttk.Treeview(self, columns=cols, show="headings")
        for c, t, w in (("ip", "Endereço IP", 130),
                        ("modelo", "Modelo / perfil", 260),
                        ("como", "Como foi identificado", 200)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tree.bind("<Double-1>", lambda _e: self.choose())

        bottom = ttk.Frame(self, padding=(8, 0, 8, 8))
        bottom.pack(fill="x")
        self.btn_use = ttk.Button(bottom, text="Usar este modem", command=self.choose,
                                  state="disabled", style="Accent.TButton")
        self.btn_use.pack(side="left")
        ttk.Button(bottom, text="Fechar", command=self.destroy).pack(side="right")
        # Cinza do tema (ui_style.MUTED), como na versão enviada; a
        # troca de tema atualiza a cor por _apply_to_widget.
        ttk.Label(self, foreground=ui_style.MUTED, wraplength=580, text=(
            "Escolha um modem na lista e clique em “Usar este modem” (ou clique "
            "duas vezes nele). Se o seu modem não aparecer, confira se o computador "
            "está no Wi-Fi ou no cabo do modem e se o modem está ligado; depois "
            "informe o IP manualmente na tela principal."
        )).pack(padx=8, pady=(0, 8))
        self.start()

    def start(self):
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._stop.clear()
        self._running = True
        self._found = []
        self.btn.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.btn_use.config(state="disabled")
        self.tree.delete(*self.tree.get_children())
        self.info.config(text="Procurando...")

        def prog(i, n):
            self._queue.put(("progress", i, n))

        def work():
            try:
                res, err = find_modems(self.profiles, progress=prog, stop=self._stop), None
            except Exception as e:  # noqa: BLE001
                res, err = [], e
            self._queue.put(("result", res, err))
        threading.Thread(target=work, daemon=True).start()
        self.after(100, self._poll)

    def stop_scan(self):
        self._stop.set()
        self.btn_stop.config(state="disabled")
        self.info.config(text="Parando...")

    def _poll(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, *data = self._queue.get_nowait()
                if kind == "progress":
                    i, n = data
                    if n:
                        self.info.config(text=f"Procurando... {i} de {n}")
                elif kind == "result":
                    res, err = data
                    self._running = False
                    self.show(res, err)
                    return
        except queue.Empty:
            pass
        if self._running:
            self.after(100, self._poll)

    def show(self, found, err):
        if not self.winfo_exists():
            return
        self.btn.config(state="normal")
        self.btn_stop.config(state="disabled")
        if err:
            self.info.config(text=f"Erro: {err}")
            return
        self._found = found
        for item in found:
            self.tree.insert("", "end", values=(
                item["host"], item["profile"].name, _HOW.get(item["how"], item["how"])))
        if found:
            self.info.config(text=f"{len(found)} modem(ns) encontrado(s).")
            self.btn_use.config(state="normal")
            first = self.tree.get_children()[0]
            self.tree.selection_set(first)
            self.tree.focus(first)
        else:
            self.info.config(text="Nenhum modem encontrado nos endereços comuns.")

    def choose(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        item = self._found[idx]
        self.on_choose(item["host"], item["profile"])
        self.destroy()
