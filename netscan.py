"""Lista os aparelhos da rede local (sem precisar da senha do modem)."""
import ipaddress
import logging
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from tkinter import filedialog, messagebox, simpledialog, ttk

import devices
import oui
import ui_style

logger = logging.getLogger(__name__)

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_HOSTS = 1024
_MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # não envia nada; só descobre a interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _local_network():
    """Rede da interface atual, com a máscara real (não assume /24).

    No Windows lê `ipconfig` (IPv4 + máscara de sub-rede); no Linux/macOS
    lê `ip addr` (inet IP/prefixo). Se não conseguir, usa /24.
    """
    me = local_ip()
    try:
        if sys.platform == "win32":
            out = subprocess.run(["ipconfig"], capture_output=True, text=True,
                                 errors="replace", creationflags=_NOWIN).stdout
            ips = re.findall(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", out)
            masks = re.findall(r"(?:Máscara de Sub-rede|Subnet Mask)[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", out)
            for ip, mask in zip(ips, masks):
                if ip == me:
                    return ipaddress.ip_network(f"{ip}/{mask}", strict=False)
            if ips and masks:
                return ipaddress.ip_network(f"{ips[0]}/{masks[0]}", strict=False)
        else:
            out = subprocess.run(["ip", "addr"], capture_output=True, text=True,
                                 errors="replace").stdout
            for ip, prefix in re.findall(r"inet (\d+\.\d+\.\d+\.\d+)/(\d+)", out):
                if ip == me:
                    return ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
    except (OSError, ValueError) as e:
        logger.debug("Não foi possível descobrir a máscara da rede: %s", e)
    return ipaddress.ip_network(me + "/24", strict=False)


def shutting_down(stop, exc):
    """True se o RuntimeError veio do programa estar fechando (não é falha da varredura).

    Com o Python encerrando, criar threads novas levanta "cannot schedule new futures
    after interpreter shutdown"; isso não merece aviso nem pilha no log.
    """
    return sys.is_finalizing() or (stop is not None and stop.is_set()) or "interpreter shutdown" in str(exc)


def _ping(ip):
    cmd = ["ping", "-n", "1", "-w", "700", ip] if sys.platform == "win32" else ["ping", "-c", "1", "-W", "1", ip]
    return subprocess.run(cmd, capture_output=True, creationflags=_NOWIN).returncode == 0


def _sweep(hosts, progress=None, stop=None, settle=0.8):
    """Manda um datagrama UDP a cada endereço só para o sistema resolver o ARP.

    É bem mais leve que um ping por aparelho (sem abrir processos): quem
    existir na rede local aparece na tabela ARP em menos de 1 segundo.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for i, ip in enumerate(hosts, 1):
            if stop is not None and stop.is_set():
                return
            for port in (137, 9):  # NetBIOS e "discard": ambos servem para disparar o ARP
                try:
                    sock.sendto(b"\x00", (ip, port))
                except OSError:
                    pass
            if progress and (i % 8 == 0 or i == len(hosts)):
                progress(i, len(hosts))
    finally:
        sock.close()
    if stop is None or not stop.wait(settle):
        return


def _arp_table():
    out = subprocess.run(["arp", "-a"], capture_output=True, text=True, errors="replace",
                         creationflags=_NOWIN).stdout
    table = {}
    # Windows: "192.168.0.1  aa-bb-cc-dd-ee-ff  dinâmico"
    # Linux/macOS: "? (192.168.0.1) at aa:bb:cc:dd:ee:ff [ether] on ..."
    for m in re.finditer(
            r"(\d+\.\d+\.\d+\.\d+)\)?\s+(?:at\s+)?([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5})",
            out):
        mac = m.group(2).replace("-", ":").upper()
        if not mac.startswith(("FF:FF", "01:00:5E")):
            table[m.group(1)] = mac
    return table


def _name(ip):
    try:
        return socket.gethostbyaddr(ip)[0]
    except OSError:
        return ""


def scan(progress=None, stop=None):
    """Retorna lista de (ip, mac, nome) dos aparelhos encontrados.

    stop: threading.Event opcional; quando sinalizado, os pings restantes
    são pulados e a varredura termina com o que já foi encontrado.
    """
    me = local_ip()
    net = _local_network()
    hosts = [str(h) for h in net.hosts()]
    if len(hosts) > MAX_HOSTS:
        logger.warning("Rede %s tem %d hosts; varrendo só os primeiros %d.",
                       net, len(hosts), MAX_HOSTS)
        hosts = hosts[:MAX_HOSTS]
    _sweep(hosts, progress, stop)
    arp = _arp_table()
    ips = sorted((ip for ip in arp if ipaddress.ip_address(ip) in net),
                 key=lambda i: ipaddress.ip_address(i))
    if me not in ips:
        ips.append(me)
    if stop is not None and stop.is_set():
        names = [""] * len(ips)
    else:
        with ThreadPoolExecutor(16) as ex:
            names = list(ex.map(_name, ips))
    return [(ip, arp.get(ip, "(este computador)"), n + ("  ← você" if ip == me else ""))
            for ip, n in zip(ips, names)]


QUICK_PORTS = (80, 443, 445, 554, 9100, 62078)


def enrich(rows, gateway="", history=None, stop=None):
    """Transforma [(ip, mac, nome)] em dicts com fabricante, tipo e histórico."""
    history = history if history is not None else {}

    def one(r):
        ip, mac, name = r
        clean = name.replace("  ← você", "")
        ven = oui.vendor(mac)
        if not clean:
            clean = devices.netbios_name(ip) if not (stop and stop.is_set()) else ""
        ports = [] if (stop and stop.is_set()) else devices.scan_ports(
            ip, QUICK_PORTS, timeout=0.4, stop=stop)
        entry = history.get(mac, {})
        return {"ip": ip, "mac": mac, "nome": name if name.strip() else clean,
                "fabricante": ven, "ports": ports,
                "tipo": devices.classify(ven, clean, ports, ip == gateway),
                "apelido": entry.get("apelido", ""), "primeira": entry.get("first", ""),
                "ultima": entry.get("last", "")}

    with ThreadPoolExecutor(16) as ex:
        return list(ex.map(one, rows))


def _ip_key(ip):
    try:
        return int(ipaddress.ip_address(ip))
    except ValueError:
        return 0


class NetworkWindow(tk.Toplevel):
    COLS = (("ip", "Endereço IP", 115), ("mac", "MAC", 135), ("nome", "Nome", 170),
            ("fabricante", "Fabricante", 150), ("tipo", "Tipo", 110),
            ("apelido", "Apelido", 100), ("situacao", "Situação", 80),
            ("primeira", "Visto 1ª vez", 110))

    def __init__(self, master, gateway="", modem=None, on_event=None):
        super().__init__(master)
        self.title("Aparelhos na rede")
        self.geometry("1000x600")
        self.minsize(820, 440)
        ui_style.apply_style(self)
        self.gateway = gateway
        self.modem = modem  # modem conectado no app (None = sem conexão)
        # on_event(action, detail): chamado quando um bloqueio ou
        # desbloqueio dá certo (o app passa log_event aqui).
        self._on_event = on_event
        self._last_block = True  # True = bloquear, False = desbloquear
        self._queue = queue.Queue()
        self._stop = threading.Event()
        # Quando o programa fecha, o Tk destrói as janelas filhas sem chamar _close:
        # o <Destroy> garante que a varredura em andamento receba o sinal de parada.
        self.bind("<Destroy>", lambda e: self._stop.set() if e.widget is self else None)
        self._running = False
        self._block_running = False
        self._busy = 0          # tarefas pontuais (portas, fabricantes)
        self.rows = []          # dicts do último resultado
        self.history = devices.load_history()
        self._sort = ("ip", False)
        self._auto_job = None
        self.filter = tk.StringVar()
        self.filter.trace_add("write", lambda *_a: self._fill())
        self.auto = tk.BooleanVar(value=False)
        self.only_untrusted = tk.BooleanVar(value=False)
        self.only_untrusted.trace_add("write", lambda *_a: self._fill())

        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        self.btn = ttk.Button(top, text="Procurar de novo", command=self.start, style="Accent.TButton")
        self.btn.pack(side="left")
        self.btn_stop = ttk.Button(top, text="Parar", command=self.stop_scan, state="disabled")
        self.btn_stop.pack(side="left", padx=(6, 0))
        ttk.Checkbutton(top, text="Atualizar automaticamente", variable=self.auto,
                        command=self._toggle_auto).pack(side="left", padx=10)
        ttk.Label(top, text="Filtrar:").pack(side="left", padx=(10, 4))
        ttk.Entry(top, textvariable=self.filter, width=22).pack(side="left")
        ttk.Checkbutton(top, text="Só não confiáveis", variable=self.only_untrusted).pack(side="left", padx=10)
        ttk.Button(top, text="Atualizar fabricantes", command=self._update_oui).pack(side="right")
        self.progress = ttk.Progressbar(self, mode="determinate", maximum=100)
        self.progress.pack(fill="x", padx=8)
        self.alert = tk.Label(self, text="", bg="#fef3c7", fg="#92400e", anchor="w", padx=10, pady=6,
                              font=ui_style._font(10, bold=True))
        self.info = ttk.Label(self, text="", style="Muted.TLabel")
        self.info.pack(fill="x", padx=8, pady=(4, 4))

        wrap = ttk.Frame(self)
        wrap.pack(fill="both", expand=True, padx=8)
        self.tree = ttk.Treeview(wrap, columns=[c[0] for c in self.COLS], show="headings",
                                 selectmode="browse")
        for c, t, w in self.COLS:
            self.tree.heading(c, text=t, command=lambda c=c: self._sort_by(c))
            self.tree.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.tag_configure("odd", background=ui_style.palette()["status_bg"])
        self.tree.tag_configure("new", foreground="#b45309")
        self.tree.tag_configure("gw", foreground=ui_style.PRIMARY_DARK)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        self.tree.bind("<Double-1>", lambda _e: self.edit_nickname())
        self.menu = tk.Menu(self, tearoff=0)
        for text, cmd in (("Dar apelido...", self.edit_nickname), ("Ver portas abertas", self.show_ports), ("Conexões e compartilhamentos...", self.open_sharing),
                          ("Marcar como meu", self.toggle_trusted), ("Abrir no navegador", self.open_browser), ("Copiar IP", lambda: self.copy("ip")),
                          ("Copiar MAC", lambda: self.copy("mac"))):
            self.menu.add_command(label=text, command=cmd)
        self.tree.bind("<Button-3>", self._popup)

        bottom = ttk.Frame(self, padding=(8, 6, 8, 2))
        bottom.pack(fill="x")
        self.btn_nick = ttk.Button(bottom, text="Apelido", command=self.edit_nickname, state="disabled")
        self.btn_ports = ttk.Button(bottom, text="Portas abertas", command=self.show_ports, state="disabled")
        self.btn_share = ttk.Button(bottom, text="Compartilhamento", command=self.open_sharing, state="disabled")
        self.btn_trust = ttk.Button(bottom, text="Marcar como meu", command=self.toggle_trusted, state="disabled")
        self.btn_block = ttk.Button(bottom, text="Bloquear", command=lambda: self._block_action(True),
                                    state="disabled", style="Danger.TButton")
        self.btn_unblock = ttk.Button(bottom, text="Desbloquear",
                                      command=lambda: self._block_action(False), state="disabled")
        for b in (self.btn_nick, self.btn_trust, self.btn_ports, self.btn_share, self.btn_block, self.btn_unblock):
            b.pack(side="left", padx=(0, 6))
        ttk.Button(bottom, text="Todos são meus", command=self.trust_all).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="Exportar HTML", command=lambda: self.export("html")).pack(side="right")
        ttk.Button(bottom, text="Exportar CSV", command=lambda: self.export("csv")).pack(side="right", padx=6)
        ttk.Label(self, style="Muted.TLabel", wraplength=900, text=(
            "Mostra os aparelhos que responderam na rede agora. Celulares com economia de bateria "
            "podem não aparecer. Itens em laranja são aparelhos novos (nunca vistos antes). "
            "Para bloquear, conecte-se ao modem primeiro (só funciona se o modelo tiver essa função)."
        )).pack(padx=8, pady=(2, 8), anchor="w")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.start()

    def _close(self):
        self._stop.set()
        if self._auto_job:
            self.after_cancel(self._auto_job)
        self.destroy()

    # ---------- varredura ----------
    def start(self):
        if self._running:
            return
        # Limpa a fila de uma varredura anterior e reinicia o sinal de parada.
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._stop.clear()
        self._running = True
        self.btn.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.progress.config(value=0)
        self.info.config(text="Procurando... 0%")

        def prog(i, n):
            # Chamado a partir das threads de trabalho: só enfileira
            # (queue é thread-safe); nada de after() aqui.
            self._queue.put(("progress", i, n))

        def work():
            try:
                raw = scan(prog, stop=self._stop)
                self._queue.put(("stage", "Identificando aparelhos..."))
                res, err = enrich(raw, self.gateway, self.history, self._stop), None
            except RuntimeError as e:
                if shutting_down(self._stop, e):
                    return
                logger.exception("Falha na varredura")
                res, err = [], e
            except Exception as e:  # noqa: BLE001
                logger.exception("Falha na varredura")
                res, err = [], e
            self._queue.put(("result", res, err))
        threading.Thread(target=work, daemon=True).start()
        self._kick_poll()

    def stop_scan(self):
        """Sinaliza a thread de varredura para encerrar."""
        self._stop.set()
        self.btn_stop.config(state="disabled")
        self.info.config(text="Parando...")

    def _toggle_auto(self):
        if self._auto_job:
            self.after_cancel(self._auto_job)
            self._auto_job = None
        if self.auto.get():
            self._schedule_auto()

    @staticmethod
    def _auto_ms():
        """Intervalo da atualização automática (Configurações > Rede), em ms."""
        try:
            from settings_ui import clamp, get_option  # noqa: PLC0415
            return clamp(get_option("scanner_auto_segundos"), 10, 3600, 60) * 1000
        except Exception:  # noqa: BLE001
            return 60000

    def _schedule_auto(self):
        def tick():
            self._auto_job = None
            if not self.auto.get():
                return
            self.start()
            self._schedule_auto()
        self._auto_job = self.after(self._auto_ms(), tick)

    _polling = False

    def _kick_poll(self):
        """Garante um (e só um) ciclo de _poll em andamento."""
        if not self._polling:
            self._polling = True
            self.after(100, self._poll)

    def _poll(self):
        """Consumido só pelo loop principal (after): esvazia a fila."""
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            while True:
                kind, *data = self._queue.get_nowait()
                if kind == "progress":
                    i, n = data
                    if n:
                        self.progress.config(value=i * 100 // n)
                        self.info.config(text=f"Procurando... {i * 100 // n}%")
                elif kind == "stage":
                    self.info.config(text=data[0])
                elif kind == "result":
                    res, err = data
                    self._running = False
                    self.show(res, err)
                elif kind == "block_result":
                    ok, err = data
                    self._block_running = False
                    self._block_done(ok, err)
                elif kind == "call":
                    self._busy -= 1
                    data[0](*data[1:])
        except queue.Empty:
            pass
        if self._running or self._block_running or self._busy:
            self.after(100, self._poll)
        else:
            self._polling = False

    def show(self, rows, err):
        if not self.winfo_exists():
            return
        self.btn.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.progress.config(value=100)
        if err:
            self.info.config(text=f"Erro: {err}")
            return
        seen_before = set(self.history)
        new = devices.update_history(self.history, rows)
        devices.save_history(self.history)
        for r in rows:
            r["new"] = bool(seen_before) and r["mac"] in new
            e = self.history.get(r["mac"], {})
            r["primeira"], r["ultima"] = e.get("first", ""), e.get("last", "")
            r["situacao"] = devices.situation(self.history, r["mac"], r["new"])
        gone = len(seen_before - {r["mac"] for r in rows})
        self.rows = rows
        self._fill()
        txt = f"{len(rows)} aparelho(s) encontrado(s)."
        if seen_before:  # na primeira vez tudo é novo: não alarma
            txt += f" {len(new)} novo(s); {gone} conhecido(s) fora da rede agora."
        if oui.is_stale():
            txt += "  Fabricantes: lista desatualizada (botão 'Atualizar fabricantes')."
        self.info.config(text=txt)
        self._update_buttons()
        intruders = [r for r in rows if r["new"] and not devices.is_trusted(self.history, r["mac"])]
        self._alert(intruders)

    def _alert(self, intruders):
        """Faixa de aviso + bipe quando entram aparelhos novos e não confiáveis."""
        if not intruders:
            self.alert.pack_forget()
            return
        names = ", ".join((r.get("apelido") or r.get("fabricante") or r["ip"]) for r in intruders[:4])
        self.alert.config(text=f"⚠ {len(intruders)} aparelho(s) novo(s) na rede: {names}. "
                               "Se forem seus, use 'Marcar como meu'.")
        self.alert.pack(fill="x", padx=8, pady=(0, 4), before=self.info)
        self.bell()
        if self.auto.get():  # varredura automática: chama atenção mesmo em segundo plano
            self.deiconify()
            self.lift()

    # ---------- confiança ----------
    def toggle_trusted(self):
        mac, r = self._selected_mac(), self._selected()
        if not mac:
            return
        trust = not devices.is_trusted(self.history, mac)
        devices.set_trusted(self.history, mac, trust)
        devices.save_history(self.history)
        r["situacao"] = devices.situation(self.history, mac, r.get("new", False))
        if trust:
            r["new"] = False
        self._fill()
        self._update_buttons()

    def trust_all(self):
        macs = [r["mac"] for r in self.rows if _MAC_RE.match(r["mac"])]
        if not macs or not messagebox.askyesno(
                "Todos são meus", f"Marcar os {len(macs)} aparelhos atuais como seus?\n"
                "Só faça isso se você reconhece todos eles.", parent=self):
            return
        for r in self.rows:
            if _MAC_RE.match(r["mac"]):
                devices.set_trusted(self.history, r["mac"], True)
                r["new"] = False
                r["situacao"] = devices.situation(self.history, r["mac"], False)
        devices.save_history(self.history)
        self.alert.pack_forget()
        self._fill()

    # ---------- lista ----------
    def _sort_by(self, col):
        rev = (not self._sort[1]) if self._sort[0] == col else False
        self._sort = (col, rev)
        self._fill()

    def _fill(self):
        sel = self._selected()
        q = self.filter.get().strip().lower()
        col, rev = self._sort
        key = (lambda r: _ip_key(r["ip"])) if col == "ip" else (lambda r: str(r.get(col, "")).lower())
        shown = [r for r in self.rows
                 if not (self.only_untrusted.get() and devices.is_trusted(self.history, r["mac"]))
                 and (not q or q in " ".join(str(r.get(c[0], "")) for c in self.COLS).lower())]
        shown.sort(key=key, reverse=rev)
        self.tree.delete(*self.tree.get_children())
        for n, r in enumerate(shown):
            name = r["nome"] + ("  (modem/roteador)" if r["ip"] == self.gateway else "")
            vals = [name if c == "nome" else r.get(c, "") for c, _t, _w in self.COLS]
            tags = ["odd"] if n % 2 else []
            if r.get("new"):
                tags.append("new")
            if r["ip"] == self.gateway:
                tags.append("gw")
            iid = self.tree.insert("", "end", values=vals, tags=tags)
            if sel and sel["mac"] == r["mac"] and sel["ip"] == r["ip"]:
                self.tree.selection_set(iid)
        arrows = {c: t for c, t, _w in self.COLS}
        for c, t in arrows.items():
            self.tree.heading(c, text=t + (("  ▼" if rev else "  ▲") if c == col else ""))

    def _selected(self):
        sel = self.tree.selection()
        if not sel:
            return None
        v = self.tree.item(sel[0], "values")
        return next((r for r in self.rows if r["ip"] == v[0] and r["mac"] == v[1]), None)

    def _selected_mac(self):
        """MAC do aparelho selecionado, ou None (nada selecionado ou
        sem MAC — ex.: "este computador" sem endereço físico)."""
        r = self._selected()
        mac = r["mac"].strip() if r else ""
        return mac if _MAC_RE.match(mac) else None

    def _update_buttons(self):
        r = self._selected()
        self.btn_nick.config(state="normal" if self._selected_mac() else "disabled")
        self.btn_ports.config(state="normal" if r else "disabled")
        self.btn_share.config(state="normal" if r else "disabled")
        mac = self._selected_mac()
        self.btn_trust.config(state="normal" if mac else "disabled",
                              text="Desmarcar como meu" if mac and devices.is_trusted(self.history, mac)
                              else "Marcar como meu")
        st = "normal" if (self.modem is not None and self._selected_mac()) else "disabled"
        self.btn_block.config(state=st)
        self.btn_unblock.config(state=st)

    _update_block_buttons = _update_buttons  # nome antigo

    def _popup(self, e):
        iid = self.tree.identify_row(e.y)
        if iid:
            self.tree.selection_set(iid)
            self.menu.tk_popup(e.x_root, e.y_root)

    # ---------- ações sobre o aparelho ----------
    def edit_nickname(self):
        mac, r = self._selected_mac(), self._selected()
        if not mac:
            return
        nick = simpledialog.askstring("Apelido", f"Apelido para {r['ip']} ({r['fabricante'] or mac}):",
                                      initialvalue=r.get("apelido", ""), parent=self)
        if nick is None:
            return
        devices.set_nickname(self.history, mac, nick)
        devices.save_history(self.history)
        r["apelido"] = nick.strip()
        self._fill()

    def copy(self, field):
        r = self._selected()
        if r:
            self.clipboard_clear()
            self.clipboard_append(r[field])
            self.info.config(text=f"{r[field]} copiado.")

    def open_sharing(self):
        """Abre a janela de conexões e compartilhamentos do aparelho selecionado."""
        r = self._selected()
        if r:
            import share_helper  # aqui dentro: share_helper importa netscan quando precisa
            share_helper.ShareWindow(self, r, gateway=self.gateway, local_net=_local_network())

    def open_browser(self):
        r = self._selected()
        if r:
            webbrowser.open(f"http://{r['ip']}/")

    def _background(self, work, done):
        """Roda work() numa thread e chama done(res, err) na interface."""
        self._busy += 1

        def target():
            try:
                res, err = work(), None
            except Exception as e:  # noqa: BLE001
                res, err = None, e
            self._queue.put(("call", done, res, err))
        threading.Thread(target=target, daemon=True).start()
        self._kick_poll()

    def show_ports(self):
        r = self._selected()
        if not r:
            return
        ip = r["ip"]
        self.info.config(text=f"Verificando portas de {ip}...")

        def done(res, err):
            if err:
                self.info.config(text=f"Erro: {err}")
                return
            ports, title = res
            r["ports"] = ports
            r["tipo"] = r["tipo"] or devices.classify(r["fabricante"], r["nome"], ports)
            self._fill()
            self.info.config(text=f"Portas de {ip} verificadas.")
            lines = [f"  {p}  {devices.COMMON_PORTS.get(p, '')}" for p in ports] or ["  nenhuma porta comum aberta"]
            messagebox.showinfo("Portas abertas", f"{ip}\n\n" + "\n".join(lines)
                                + (f"\n\nPágina do aparelho: {title}" if title else ""), parent=self)

        def work():
            ports = devices.scan_ports(ip)
            web = next((p for p in (80, 443, 8080) if p in ports), None)
            return ports, (devices.http_title(ip, web) if web else "")
        self._background(work, done)

    def _update_oui(self):
        self.info.config(text="Baixando lista de fabricantes do IEEE...")

        def done(n, err):
            if err:
                self.info.config(text="Não consegui baixar a lista de fabricantes.")
                messagebox.showerror("Fabricantes", f"Falha no download: {err}", parent=self)
                return
            self.info.config(text=f"{n} fabricantes carregados. Procurando de novo...")
            self.start()
        self._background(oui.update_from_ieee, done)

    def export(self, kind):
        if not self.rows:
            messagebox.showinfo("Exportar", "Procure os aparelhos antes de exportar.", parent=self)
            return
        ext = "." + kind
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=ext, initialfile=f"aparelhos-{time.strftime('%Y%m%d-%H%M')}{ext}",
            filetypes=[(kind.upper(), "*" + ext)])
        if not path:
            return
        try:
            (devices.export_csv if kind == "csv" else devices.export_html)(
                sorted(self.rows, key=lambda r: _ip_key(r["ip"])), path)
        except OSError as e:
            messagebox.showerror("Exportar", str(e), parent=self)
            return
        self.info.config(text=f"Exportado em {path}")

    # ---------- bloquear / desbloquear ----------
    def _block_action(self, block):
        mac = self._selected_mac()
        if not mac or self.modem is None:
            return
        ip = self._selected()["ip"]
        if ip == self.gateway:
            messagebox.showwarning("Não é possível bloquear",
                                   "Este é o próprio modem/roteador. Bloquear o endereço dele "
                                   "cortaria o acesso de todo mundo à internet.")
            return
        if block:
            ok = messagebox.askyesno("Bloquear aparelho",
                                     "Bloquear este aparelho? Ele não vai mais conseguir usar o Wi-Fi.")
        else:
            ok = messagebox.askyesno("Desbloquear aparelho",
                                     "Desbloquear este aparelho? Ele vai poder usar o Wi-Fi novamente.")
        if not ok:
            return
        self._last_block = block
        self._block_running = True
        self.btn_block.config(state="disabled")
        self.btn_unblock.config(state="disabled")
        self.info.config(text="Enviando ao modem...")
        modem = self.modem

        def work():
            try:
                if block:
                    modem.block_device(mac)
                else:
                    modem.unblock_device(mac)
                self._queue.put(("block_result", True, None))
            except Exception as e:  # noqa: BLE001
                self._queue.put(("block_result", False, e))
        threading.Thread(target=work, daemon=True).start()
        self._kick_poll()

    def _block_done(self, ok, err):
        if not self.winfo_exists():
            return
        if ok:
            if self._on_event is not None:
                mac = self._selected_mac() or ""
                action = "Bloquear aparelho" if self._last_block else "Desbloquear aparelho"
                try:
                    self._on_event(action, mac)
                except Exception:  # noqa: BLE001
                    pass
            self.info.config(text="Feito. Atualizando a lista...")
            messagebox.showinfo("Pronto", "Comando enviado ao modem.")
        else:
            self.info.config(text="Não foi possível bloquear/desbloquear.")
            messagebox.showerror("Não foi possível", str(err))
        self.start()  # atualiza a lista de aparelhos
