"""Janela "Ferramentas de rede": latência, segurança, Wi-Fi, DNS, Wake-on-LAN e relatório."""
import json
import logging
import queue
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import conn_monitor
import devices
import net_tools
import netscan
import profiles
import report
import ui_style
import upnp

logger = logging.getLogger(__name__)

PING_COUNT = 20
LEVEL_TEXT = {"alto": "ALTO", "medio": "MÉDIO", "info": "INFO"}


class NetToolsWindow(tk.Toplevel):
    def __init__(self, master, gateway="", modem=None, monitor=None):
        super().__init__(master)
        self.gateway = gateway
        self.modem = modem  # modem conectado no app (None = sem conexão)
        # monitor: (ligado?, ligar/desligar) do app; None = só mostra o histórico.
        self.monitor = monitor
        self.title("Ferramentas de rede")
        self.geometry("760x560")
        self.minsize(640, 460)
        ui_style.apply_style(self)
        self._stop = threading.Event()
        # Quando o programa fecha, o Tk destrói as janelas filhas sem chamar _close:
        # o <Destroy> garante que a varredura em andamento receba o sinal de parada.
        self.bind("<Destroy>", lambda e: (self._stop.set(), self._use_stop.set()) if e.widget is self else None)
        # Resultados para o relatório.
        self.last = {"latency": None, "findings": None, "dns": None}
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=8)
        self._build_latency()
        self._build_security()
        self._build_wifi()
        self._build_dns()
        self._build_ips()
        self._build_usage()
        self._build_outages()
        self._build_upnp()
        self._build_wol()
        self._build_report()
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _close(self):
        self._stop.set()
        self._use_stop.set()
        t = self._use_thread
        if t is not None:
            t.join(timeout=1)  # a thread guarda a janela; sem isso o Tk pode cair ao liberá-la
        self.destroy()

    def _bg(self, work, done):
        """Roda `work` numa thread e chama `done(resultado, erro)` na interface."""
        box = {}

        def run():
            try:
                box["v"] = work()
            except RuntimeError as e:
                if netscan.shutting_down(self._stop, e):
                    return  # programa fechando: nada a mostrar
                logger.exception("Falha numa ferramenta de rede")
                box["e"] = e
            except Exception as e:  # o erro volta para a tela; não derruba a thread
                logger.exception("Falha numa ferramenta de rede")
                box["e"] = e
        t = threading.Thread(target=run, daemon=True)
        t.start()

        def poll():
            if not self.winfo_exists():
                return
            if t.is_alive():
                self.after(120, poll)
            else:
                done(box.get("v"), box.get("e"))
        self.after(120, poll)

    def _tab(self, title):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text=title)
        return f

    @staticmethod
    def _tree(parent, cols, height=10):
        tree = ttk.Treeview(parent, columns=[c[0] for c in cols], show="headings", height=height)
        for key, text, w in cols:
            tree.heading(key, text=text)
            tree.column(key, width=w, anchor="w")
        tree.pack(fill="both", expand=True)
        return tree

    # ---------- latência ----------
    def _build_latency(self):
        f = self._tab("Latência")
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        self.btn_lat = ttk.Button(bar, text="Medir (20 pings cada)", style="Accent.TButton",
                                  command=self.run_latency)
        self.btn_lat.pack(side="left")
        self.btn_lat_stop = ttk.Button(bar, text="Parar", state="disabled", command=self._stop_lat)
        self.btn_lat_stop.pack(side="left", padx=6)
        self.lat_info = ttk.Label(f, text="Mede o atraso e a perda até o modem e a internet.",
                                  style="Muted.TLabel", wraplength=700)
        self.lat_info.pack(fill="x", pady=6)
        self.lat_tree = self._tree(f, (("alvo", "Destino", 200), ("perda", "Perda", 80),
                                       ("media", "Média (ms)", 100), ("max", "Máx (ms)", 100),
                                       ("jitter", "Variação", 100)), 5)
        self.lat_verdict = ttk.Label(f, text="", wraplength=700, font=ui_style._font(10, bold=True))
        self.lat_verdict.pack(fill="x", pady=8)
        self._lat_stop = threading.Event()

    def _lat_targets(self):
        t = {}
        if self.gateway:
            t["gateway"] = self.gateway
        t["Cloudflare (1.1.1.1)"] = "1.1.1.1"
        t["Google (8.8.8.8)"] = "8.8.8.8"
        return t

    def _stop_lat(self):
        self._lat_stop.set()

    def run_latency(self, ping=None):
        ping = ping or net_tools.ping_ms
        self._lat_stop.clear()
        self.btn_lat.config(state="disabled")
        self.btn_lat_stop.config(state="normal")
        self.lat_tree.delete(*self.lat_tree.get_children())
        self.lat_verdict.config(text="")
        targets = self._lat_targets()
        self._samples = {k: [] for k in targets}

        def work():
            for _ in range(PING_COUNT):
                for k, host in targets.items():
                    if self._lat_stop.is_set() or self._stop.is_set():
                        return
                    self._samples[k].append(ping(host))
        self._bg(work, self._lat_done)
        self._lat_tick()

    def _lat_tick(self):
        if not self.winfo_exists() or str(self.btn_lat.cget("state")) != "disabled":
            return
        done = max((len(v) for v in self._samples.values()), default=0)
        self.lat_info.config(text=f"Medindo... {done}/{PING_COUNT}")
        self.after(300, self._lat_tick)

    def _lat_done(self, _res, err):
        self.btn_lat.config(state="normal")
        self.btn_lat_stop.config(state="disabled")
        if err:
            self.lat_info.config(text=f"Erro: {err}")
            return
        stats = {k: net_tools.latency_stats(v) for k, v in self._samples.items() if v}
        for k, s in stats.items():
            self.lat_tree.insert("", "end", values=(
                self.gateway + " (modem)" if k == "gateway" else k, f"{s['loss']}%",
                s["avg"] if s["avg"] is not None else "—", s["max"] if s["max"] is not None else "—",
                s["jitter"]))
        self.last["latency"] = stats
        self.lat_info.config(text="Medição concluída.")
        self.lat_verdict.config(text=net_tools.latency_verdict(stats))

    # ---------- segurança ----------
    def _build_security(self):
        f = self._tab("Segurança")
        self.btn_sec = ttk.Button(f, text="Procurar portas perigosas", style="Accent.TButton",
                                  command=self.run_security)
        self.btn_sec.pack(anchor="w")
        self.sec_info = ttk.Label(f, text="Varre os aparelhos da rede atrás de Telnet, RDP, VNC, "
                                          "câmeras abertas e gerenciamento remoto.",
                                  style="Muted.TLabel", wraplength=700)
        self.sec_info.pack(fill="x", pady=6)
        self.sec_tree = self._tree(f, (("nivel", "Nível", 70), ("msg", "Achado", 620)), 14)
        self.sec_tree.tag_configure("alto", foreground="#b91c1c")
        self.sec_tree.tag_configure("medio", foreground="#b45309")

    def run_security(self, scan=None, audit=None):
        scan = scan or (lambda: netscan.scan(stop=self._stop))
        audit = audit or net_tools.audit_ports
        self.btn_sec.config(state="disabled")
        self.sec_info.config(text="Procurando aparelhos e testando portas...")
        self.sec_tree.delete(*self.sec_tree.get_children())

        def work():
            rows = [{"ip": ip, "nome": name} for ip, _mac, name in scan()]
            return len(rows), audit(rows, stop=self._stop, gateway=self.gateway)
        self._bg(work, self._sec_done)

    def _sec_done(self, res, err):
        self.btn_sec.config(state="normal")
        if err:
            self.sec_info.config(text=f"Erro: {err}")
            return
        n, findings = res
        self.last["findings"] = [(lvl, msg) for lvl, msg in findings]
        for lvl, msg in findings:
            self.sec_tree.insert("", "end", values=(LEVEL_TEXT.get(lvl, lvl), msg), tags=(lvl,))
        self.sec_info.config(text=f"{n} aparelho(s) testado(s): " + (
            f"{len(findings)} achado(s)." if findings else "nenhuma porta perigosa aberta."))

    # ---------- Wi-Fi ----------
    def _build_wifi(self):
        f = self._tab("Canais Wi-Fi")
        self.btn_wifi = ttk.Button(f, text="Ler redes vizinhas", style="Accent.TButton",
                                   command=self.run_wifi)
        self.btn_wifi.pack(anchor="w")
        self.wifi_info = ttk.Label(f, text="Mostra quais canais de 2,4 GHz estão mais cheios e "
                                           "sugere o melhor (1, 6 ou 11).",
                                   style="Muted.TLabel", wraplength=700)
        self.wifi_info.pack(fill="x", pady=6)
        self.wifi_tree = self._tree(f, (("ssid", "Rede", 300), ("canal", "Canal", 80),
                                        ("sinal", "Sinal", 80)), 14)

    def run_wifi(self, scan=None):
        scan = scan or net_tools.scan_wifi
        self.btn_wifi.config(state="disabled")
        self.wifi_info.config(text="Lendo...")
        self.wifi_tree.delete(*self.wifi_tree.get_children())
        self._bg(scan, self._wifi_done)

    def _wifi_done(self, res, err):
        self.btn_wifi.config(state="normal")
        if err:
            self.wifi_info.config(text=f"Erro: {err}")
            return
        nets, msg = res
        if msg:
            self.wifi_info.config(text=msg)
            return
        for n in sorted(nets, key=lambda n: (n["channel"], -n["signal"])):
            self.wifi_tree.insert("", "end", values=(n["ssid"], n["channel"], f"{n['signal']}%"))
        best, load = net_tools.best_channel(nets)
        self.wifi_info.config(text=(
            f"{len(nets)} rede(s) vistas. Canal menos congestionado: {best} "
            f"(carga {load[best]}). Troque o canal do seu Wi-Fi na página do modem."))

    # ---------- DNS ----------
    def _build_dns(self):
        f = self._tab("DNS")
        self.btn_dns = ttk.Button(f, text="Testar DNS", style="Accent.TButton", command=self.run_dns)
        self.btn_dns.pack(anchor="w")
        self.dns_info = ttk.Label(f, text="Compara a velocidade de resposta e avisa se algum DNS "
                                          "redireciona domínios que não existem.",
                                  style="Muted.TLabel", wraplength=700)
        self.dns_info.pack(fill="x", pady=6)
        self.dns_tree = self._tree(f, (("nome", "Servidor", 200), ("ip", "IP", 130),
                                       ("ms", "Tempo (ms)", 100), ("obs", "Observação", 260)), 8)
        ttk.Label(f, style="Muted.TLabel", wraplength=700, text=(
            "Para trocar o DNS: no modem (rede/DHCP) para valer na casa toda, ou em Configurações > "
            "Rede e Internet > Wi-Fi/Ethernet > Atribuição de servidor DNS, só neste PC.")
        ).pack(fill="x", pady=8)

    def run_dns(self, ask=None):
        servers = dict(net_tools.DNS_SERVERS)
        if self.gateway:
            servers = {"Modem": self.gateway, **servers}
        ask = ask or net_tools.dns_ask
        self.btn_dns.config(state="disabled")
        self.dns_info.config(text="Testando...")
        self.dns_tree.delete(*self.dns_tree.get_children())
        self._bg(lambda: net_tools.dns_benchmark(servers, ask=ask), self._dns_done)

    def _dns_done(self, res, err):
        self.btn_dns.config(state="normal")
        if err:
            self.dns_info.config(text=f"Erro: {err}")
            return
        self.last["dns"] = res
        for r in res:
            obs = ("REDIRECIONA domínios inexistentes!" if r["hijack"]
                   else "Sem resposta" if r["ms"] is None else "")
            self.dns_tree.insert("", "end", values=(r["name"], r["ip"],
                                                    r["ms"] if r["ms"] is not None else "—", obs))
        ok = [r for r in res if r["ms"] is not None and not r["hijack"]]
        self.dns_info.config(text=f"Mais rápido: {ok[0]['name']} ({ok[0]['ms']} ms)." if ok
                             else "Nenhum DNS respondeu.")

    # ---------- IPs (conflito / troca de dono) ----------
    @staticmethod
    def _ip_map_path():
        return profiles.user_data_dir() / "ip_map.json"

    def _build_ips(self):
        f = self._tab("Conflito de IP")
        self.btn_ips = ttk.Button(f, text="Verificar IPs", style="Accent.TButton", command=self.run_ips)
        self.btn_ips.pack(anchor="w")
        self.ips_info = ttk.Label(f, text=(
            "Confirma conflito no seu PC e avisa quando um IP passou para outro aparelho desde a "
            "última verificação. Isso pode ser troca normal do DHCP ou conflito: use a aba "
            "'IP fixo' (em Compartilhamento) para reservar o IP e evitar os dois."),
            style="Muted.TLabel", wraplength=700)
        self.ips_info.pack(fill="x", pady=6)
        self.ips_tree = self._tree(f, (("ip", "IP", 130), ("antes", "Dono antes (MAC)", 190),
                                       ("agora", "Dono agora (MAC)", 190)), 10)

    def run_ips(self, scan=None, duplicates=None):
        scan = scan or (lambda: netscan.scan(stop=self._stop))
        duplicates = duplicates or net_tools.own_duplicate_ips
        self.btn_ips.config(state="disabled")
        self.ips_info.config(text="Procurando aparelhos...")
        self.ips_tree.delete(*self.ips_tree.get_children())
        path = self._ip_map_path()

        def work():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
            changes, current = net_tools.ip_owner_changes(previous, scan())
            try:
                path.write_text(json.dumps(current, indent=1), encoding="utf-8")
            except OSError:
                logger.warning("Não foi possível salvar %s", path)
            return changes, duplicates(), bool(previous)
        self._bg(work, self._ips_done)

    def _ips_done(self, res, err):
        self.btn_ips.config(state="normal")
        if err:
            self.ips_info.config(text=f"Erro: {err}")
            return
        changes, dups, had_previous = res
        for ip, old, new in changes:
            self.ips_tree.insert("", "end", values=(ip, old, new))
        parts = []
        if dups:
            parts.append("CONFLITO CONFIRMADO no seu PC: " + ", ".join(dups) + ".")
        if changes:
            parts.append(f"{len(changes)} IP(s) mudaram de aparelho desde a última vez.")
        if not parts:
            parts.append("Nada suspeito." if had_previous
                         else "Primeira verificação salva: rode de novo mais tarde para comparar.")
        self.ips_info.config(text=" ".join(parts))

    # ---------- uso por aparelho ----------
    USAGE_EVERY = 5  # segundos entre as leituras

    def _build_usage(self):
        f = self._tab("Uso por aparelho")
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        self.btn_use = ttk.Button(bar, text="Iniciar", style="Accent.TButton", command=self.start_usage)
        self.btn_use.pack(side="left")
        self.btn_use_stop = ttk.Button(bar, text="Parar", state="disabled", command=self.stop_usage)
        self.btn_use_stop.pack(side="left", padx=6)
        self.use_info = ttk.Label(f, text=(
            "Lê do modem os contadores de tráfego de cada aparelho e mostra quem usa mais agora. "
            "Precisa estar conectado ao modem, e só funciona se o modelo informar esses contadores."),
            style="Muted.TLabel", wraplength=700)
        self.use_info.pack(fill="x", pady=6)
        self.use_tree = self._tree(f, (("nome", "Aparelho", 200), ("mac", "MAC", 150),
                                       ("campo", "Contador", 150), ("taxa", "Agora", 100)), 12)
        self._use_q = queue.Queue()
        self._use_stop = threading.Event()
        self._use_running = False
        self._use_thread = None

    def start_usage(self, sample=None):
        """sample: função sem argumentos que devolve a lista de aparelhos do modem."""
        if sample is None:
            if self.modem is None or not hasattr(self.modem, "devices"):
                messagebox.showwarning("Sem conexão", "Conecte-se a um modem que liste os aparelhos "
                                       "(por exemplo, os Intelbras com API).", parent=self)
                return
            sample = self.modem.devices
        self._use_stop.clear()
        self._use_running = True
        self.btn_use.config(state="disabled")
        self.btn_use_stop.config(state="normal")
        self.use_tree.delete(*self.use_tree.get_children())
        self.use_info.config(text="Lendo o modem...")

        def work():
            prev, t_prev = None, 0.0
            while not self._use_stop.is_set() and not self._stop.is_set():
                try:
                    devs = sample()
                    now = time.monotonic()
                    snap = net_tools.snapshot_counters(devs)
                    if not snap and prev is None:
                        keys = sorted({str(k) for d in devs if isinstance(d, dict) for k in d})
                        self._use_q.put(("none", keys))
                        return
                    if prev is not None:
                        self._use_q.put(("rates", net_tools.traffic_rates(prev, snap, now - t_prev)))
                    prev, t_prev = snap, now
                except Exception as e:  # o erro vai para a tela; a leitura para
                    logger.exception("Falha ao ler o uso por aparelho")
                    self._use_q.put(("error", str(e)))
                    return
                self._use_stop.wait(self.USAGE_EVERY)
            self._use_q.put(("stopped", None))
        self._use_thread = threading.Thread(target=work, daemon=True)
        self._use_thread.start()
        self._use_poll()

    def stop_usage(self):
        self._use_stop.set()

    def _use_poll(self):
        if not self.winfo_exists():
            return
        end = False
        while True:
            try:
                kind, data = self._use_q.get_nowait()
            except queue.Empty:
                break
            if kind == "rates":
                self.use_tree.delete(*self.use_tree.get_children())
                for label, mac, key, bps in data[:30]:
                    self.use_tree.insert("", "end", values=(label, mac, key, net_tools.human_rate(bps)))
                self.use_info.config(text=f"Atualiza a cada {self.USAGE_EVERY} s. "
                                          "Os valores são a velocidade entre duas leituras.")
            elif kind == "none":
                self.use_info.config(text=(
                    "Este modelo não informa contadores de tráfego por aparelho. Campos que ele "
                    "devolve: " + (", ".join(data) or "nenhum") + "."))
                end = True
            elif kind == "error":
                self.use_info.config(text=f"Erro ao ler o modem: {data}")
                end = True
            else:
                end = True
        if end:
            self._use_running = False
            self.btn_use.config(state="normal")
            self.btn_use_stop.config(state="disabled")
            return
        self.after(500, self._use_poll)

    # ---------- quedas de conexão ----------
    @staticmethod
    def _outages_path():
        return conn_monitor.user_path()

    def _build_outages(self):
        f = self._tab("Quedas")
        self.mon_var = tk.BooleanVar(value=bool(self.monitor and self.monitor[0]()))
        chk = ttk.Checkbutton(f, text="Monitorar a internet em segundo plano (enquanto o programa estiver aberto)",
                              variable=self.mon_var, command=self._toggle_monitor,
                              state="normal" if self.monitor else "disabled")
        chk.pack(anchor="w")
        self.out_info = ttk.Label(f, text="", style="Muted.TLabel", wraplength=700)
        self.out_info.pack(fill="x", pady=6)
        self.out_tree = self._tree(f, (("inicio", "Caiu em", 160), ("fim", "Voltou em", 160),
                                       ("dur", "Duração", 120)), 12)
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(6, 0))
        ttk.Button(bar, text="Atualizar", command=self.refresh_outages).pack(side="left")
        ttk.Button(bar, text="Limpar histórico", command=self.clear_outages).pack(side="left", padx=6)
        self.refresh_outages()

    def _toggle_monitor(self):
        if self.monitor:
            self.monitor[1](self.mon_var.get())

    def refresh_outages(self):
        outages = conn_monitor.load_outages(self._outages_path())
        self.out_tree.delete(*self.out_tree.get_children())
        fmt = lambda t: t.replace("T", " ") if t else "—"
        for o in reversed(outages[-100:]):
            self.out_tree.insert("", "end", values=(fmt(o.get("start")), fmt(o.get("end")),
                                                    conn_monitor.human_duration(o.get("seconds"))))
        n, total = conn_monitor.summarize(outages, days=7)
        self.last["outages"] = outages
        self.out_info.config(text=(
            f"Últimos 7 dias: {n} queda(s), {conn_monitor.human_duration(total)} fora do ar."
            if outages else "Nenhuma queda registrada. Ligue o monitor para começar a registrar."))

    def clear_outages(self):
        if messagebox.askyesno("Limpar histórico", "Apagar o histórico de quedas?", parent=self):
            conn_monitor.save_outages(self._outages_path(), [])
            self.refresh_outages()

    # ---------- portas abertas por UPnP ----------
    def _build_upnp(self):
        f = self._tab("Portas (UPnP)")
        self.btn_upnp = ttk.Button(f, text="Ler do modem", style="Accent.TButton", command=self.run_upnp)
        self.btn_upnp.pack(anchor="w")
        self.upnp_info = ttk.Label(f, text=(
            "Mostra as portas que programas e aparelhos pediram ao modem para abrir para a internet. "
            "Se não reconhece alguma, feche-a na página do modem (UPnP ou redirecionamento de portas)."),
            style="Muted.TLabel", wraplength=700)
        self.upnp_info.pack(fill="x", pady=6)
        self.upnp_tree = self._tree(f, (("ext", "Porta externa", 100), ("proto", "Protocolo", 80),
                                        ("ip", "Aparelho", 120), ("int", "Porta interna", 100),
                                        ("desc", "Descrição", 220)), 12)

    def run_upnp(self, lister=None):
        lister = lister or upnp.list_mappings
        self.btn_upnp.config(state="disabled")
        self.upnp_info.config(text="Procurando o modem...")
        self.upnp_tree.delete(*self.upnp_tree.get_children())
        self._bg(lister, self._upnp_done)

    def _upnp_done(self, res, err):
        self.btn_upnp.config(state="normal")
        if err:
            self.upnp_info.config(text=f"Erro: {err}")
            return
        maps, msg = res
        if msg:
            self.upnp_info.config(text=msg)
            return
        for m in maps:
            self.upnp_tree.insert("", "end", values=(m["externa"], m["protocolo"], m["ip"],
                                                     m["interna"], m["descricao"]))
        self.upnp_info.config(text=(f"{len(maps)} porta(s) aberta(s) por UPnP."
                                    if maps else "Nenhuma porta aberta por UPnP."))

    # ---------- Wake-on-LAN ----------
    def _build_wol(self):
        f = self._tab("Ligar PC (WoL)")
        ttk.Label(f, style="Muted.TLabel", wraplength=700, text=(
            "Envia o 'pacote mágico' para ligar um PC desligado. O PC precisa ter o Wake-on-LAN "
            "ativo na BIOS e na placa de rede, e estar no cabo (no Wi-Fi quase nunca funciona).")
        ).pack(fill="x", pady=(0, 6))
        self.wol_tree = self._tree(f, (("apelido", "Apelido", 220), ("mac", "MAC", 180)), 10)
        for mac, v in sorted(devices.load_history().items(), key=lambda kv: kv[1].get("apelido", "")):
            self.wol_tree.insert("", "end", values=(v.get("apelido", ""), mac))
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=6)
        ttk.Label(bar, text="Ou digite o MAC:").pack(side="left")
        self.wol_mac = tk.StringVar()
        ttk.Entry(bar, textvariable=self.wol_mac, width=22).pack(side="left", padx=6)
        ttk.Button(bar, text="Ligar", style="Accent.TButton", command=self.wake).pack(side="left")
        self.wol_info = ttk.Label(f, text="", style="Muted.TLabel")
        self.wol_info.pack(fill="x")

    def wake(self, send=None):
        send = send or net_tools.send_wol
        mac = self.wol_mac.get().strip()
        if not mac:
            sel = self.wol_tree.selection()
            mac = self.wol_tree.item(sel[0], "values")[1] if sel else ""
        try:
            send(mac)
        except ValueError as e:
            self.wol_info.config(text=str(e))
        except OSError as e:
            self.wol_info.config(text=f"Não foi possível enviar: {e}")
        else:
            self.wol_info.config(text=f"Pacote enviado para {mac}. Aguarde o PC ligar.")

    # ---------- relatório ----------
    def _build_report(self):
        f = self._tab("Relatório")
        ttk.Label(f, style="Muted.TLabel", wraplength=700, text=(
            "Gera um arquivo HTML com o que foi medido nesta janela (latência, DNS e segurança) "
            "e os aparelhos já vistos. Rode as outras abas antes para o relatório sair completo. "
            "Abra no navegador e imprima em PDF se quiser.")).pack(fill="x", pady=(0, 8))
        ttk.Button(f, text="Gerar relatório...", style="Accent.TButton", command=self.make_report
                   ).pack(anchor="w")

    def build_report_html(self):
        checks = []
        for k, s in (self.last["latency"] or {}).items():
            name = f"Latência {self.gateway} (modem)" if k == "gateway" else f"Latência {k}"
            ok = s["loss"] < 5 and (s["avg"] or 0) <= 150
            checks.append((name, ok, f"perda {s['loss']}%, média {s['avg']} ms, variação {s['jitter']} ms"))
        for r in self.last["dns"] or []:
            ok = r["ms"] is not None and not r["hijack"]
            checks.append((f"DNS {r['name']}", ok, "redireciona domínios inexistentes" if r["hijack"]
                           else f"{r['ms']} ms" if r["ms"] is not None else "sem resposta"))
        if self.last.get("outages"):
            n, total = conn_monitor.summarize(self.last["outages"], days=7)
            checks.append(("Quedas nos últimos 7 dias", n == 0,
                           f"{n} queda(s), {conn_monitor.human_duration(total)} fora do ar"))
        findings = [(("critico" if lvl == "alto" else lvl), msg) for lvl, msg in self.last["findings"] or []]
        return report.build_report({"Modem": self.gateway or "—"}, checks=checks, findings=findings,
                                   devices=devices.load_history())

    def make_report(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".html",
                                            initialfile="relatorio-rede.html",
                                            filetypes=[("Página HTML", "*.html")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.build_report_html())
        except OSError as e:
            messagebox.showerror("Não salvou", str(e), parent=self)
            return
        webbrowser.open(path)
