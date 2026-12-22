"""Janela de Diagnóstico: resumo da conexão, testes de rede, segurança e reinício."""
import logging
import socket
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import devices
import report
import security
import speedtest
import summary
import ui_style

try:
    import speed_history
except ImportError:  # sem speed_history, a medição não é gravada
    speed_history = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)


def _tcp(host, port, timeout=2.0):
    """Tempo (ms) para abrir uma conexão TCP, ou None."""
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return round((time.perf_counter() - t0) * 1000)
    except OSError:
        return None


def run_checks(host):
    """[(teste, ok, detalhe)] — roda em thread."""
    out = []
    ms = _tcp(host, 80)
    if ms is None:
        ms = _tcp(host, 443)
    out.append(("Modem responde", ms is not None,
                f"{ms} ms" if ms is not None else f"{host} não respondeu nas portas 80/443"))
    try:
        ip = socket.gethostbyname("www.google.com")
        out.append(("DNS funciona", True, f"www.google.com → {ip}"))
    except OSError as e:
        out.append(("DNS funciona", False, f"falhou: {e}"))
    got = [(h, p, _tcp(h, p)) for h, p in (("1.1.1.1", 443), ("8.8.8.8", 53))]
    ok = [x for x in got if x[2] is not None]
    out.append(("Internet", bool(ok),
                ", ".join(f"{h}: {m} ms" for h, _p, m in ok) if ok
                else "sem resposta da internet (verifique o sinal do provedor)"))
    return out


def wait_reboot(host, timeout=240):
    """Espera o modem cair e voltar. True se voltou."""
    t0, went_down = time.time(), False
    while time.time() - t0 < timeout:
        up = _tcp(host, 80, 1.5) is not None or _tcp(host, 443, 1.5) is not None
        if not up:
            went_down = True
        elif went_down:
            return True
        time.sleep(3)
    return False


class DiagnosticsWindow(tk.Toplevel):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.title("Diagnóstico e segurança")
        self.geometry("720x560")
        ui_style.apply_style(self)
        m = app.modem
        prof = m.profile
        card = ttk.LabelFrame(self, text="Resumo da conexão", padding=10, style="Card.TLabelframe")
        card.pack(fill="x", padx=10, pady=(10, 6))
        for i, (k, v) in enumerate((
                ("Modelo", prof.name), ("Endereço", app.host.get()),
                ("Perfil", "testado" if prof.verified else "experimental (nunca testado)"),
                ("Páginas conhecidas", str(len(m.pages))))):
            ttk.Label(card, text=k + ":", style="White.TLabel").grid(row=i // 2, column=(i % 2) * 2, sticky="w", padx=(0, 6))
            ttk.Label(card, text=v, style="WhiteSection.TLabel").grid(row=i // 2, column=(i % 2) * 2 + 1, sticky="w", padx=(0, 24))

        self.extra = {}                       # dados lidos da página de status
        self.last_checks, self.last_findings, self.last_speed = [], [], None
        self.extra_labels = ttk.Label(card, text="Lendo a página de status...", style="WhiteMuted.TLabel")
        self.extra_labels.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.app.run(lambda: summary.fetch_summary(m), self._summary_done)

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=10, pady=4)
        self.b_run = ttk.Button(bar, text="Testar conexão", command=self.run_tests, style="Accent.TButton")
        self.b_sec = ttk.Button(bar, text="Verificar segurança", command=self.run_security)
        self.b_speed = ttk.Button(bar, text="Teste de velocidade", command=self.run_speed)
        self.b_report = ttk.Button(bar, text="Gerar relatório", command=self.make_report)
        self.b_boot = ttk.Button(bar, text="Reiniciar modem", command=self.reboot, style="Danger.TButton")
        for b in (self.b_run, self.b_speed, self.b_sec, self.b_report, self.b_boot):
            b.pack(side="left", padx=(0, 6))
        # Segunda linha: o histórico de velocidade não cabe na primeira
        # (os 5 botões já pedem ~720 px); fica aqui, sozinho.
        bar2 = ttk.Frame(self)
        bar2.pack(fill="x", padx=10, pady=(0, 4))
        self.b_hist = ttk.Button(bar2, text="Histórico de velocidade",
                                 command=self.open_speed_history)
        self.b_hist.pack(side="left")
        self.tree = ttk.Treeview(self, columns=("teste", "res", "det"), show="headings", height=6)
        for c, t, w in (("teste", "Teste", 150), ("res", "Resultado", 90), ("det", "Detalhe", 440)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        self.tree.tag_configure("ok", foreground=ui_style.SUCCESS)
        self.tree.tag_configure("bad", foreground=ui_style.DANGER)
        self.tree.pack(fill="x", padx=10, pady=(4, 6))
        ttk.Label(self, text="Segurança", style="Section.TLabel").pack(anchor="w", padx=10)
        self.out = tk.Text(self, height=12, wrap="word", state="disabled", relief="flat",
                           background=ui_style.SURFACE, foreground=ui_style.TEXT, padx=8, pady=6)
        self.out.tag_configure("crítico", foreground=ui_style.DANGER)
        self.out.tag_configure("atenção", foreground="#b45309")
        self.out.tag_configure("info", foreground=ui_style.MUTED)
        self.out.tag_configure("ok", foreground=ui_style.SUCCESS)
        self.out.pack(fill="both", expand=True, padx=10, pady=(2, 10))
        self.status = ttk.Label(self, text="", style="Status.TLabel")
        self.status.pack(fill="x", side="bottom")
        self.run_tests()

    def _summary_done(self, res, err):
        if not self._alive():
            return
        self.extra = res or {}
        self.extra_labels.config(
            text="   ·   ".join(f"{k}: {v}" for k, v in self.extra.items())
            if self.extra else "Dados do provedor (IP WAN, tempo ligado) não encontrados neste modelo.")

    def make_report(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".html", filetypes=[("HTML", "*.html")],
            initialfile=f"relatorio-modem-{time.strftime('%Y%m%d-%H%M')}.html")
        if not path:
            return
        prof = self.app.modem.profile
        info = {"Modelo": prof.name, "Endereço": self.app.host.get(),
                "Perfil": "testado" if prof.verified else "experimental"}
        doc = report.build_report(info, self.extra, self.last_checks, self.last_speed,
                                  self.last_findings, devices.load_history())
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(doc)
        except OSError as e:
            messagebox.showerror("Relatório", str(e), parent=self)
            return
        self.status.config(text=f"Relatório salvo em {path}")

    def _alive(self):
        try:
            return self.winfo_exists()
        except tk.TclError:
            return False

    def run_tests(self):
        host = self.app.host.get().strip()
        self.status.config(text="Testando...")
        self.b_run.config(state="disabled")

        def done(res, err):
            if not self._alive():
                return
            self.b_run.config(state="normal")
            self.tree.delete(*self.tree.get_children())
            self.last_checks = res or []
            if err:
                self.status.config(text=f"Erro: {err}")
                return
            for name, ok, det in res:
                self.tree.insert("", "end", values=(name, "OK" if ok else "FALHOU", det),
                                 tags=("ok" if ok else "bad",))
            self.status.config(text="Testes concluídos.")
        self.app.run(lambda: run_checks(host), done)

    def run_speed(self):
        self.b_speed.config(state="disabled")
        self.status.config(text="Teste de velocidade: medindo latência...")
        app = self.app

        def prog(stage, mbps):
            msg = f"Teste de velocidade: {stage}" + (f" {mbps} Mbps" if mbps else "")
            app._job_queue.put((lambda _r, _e, m=msg: self._alive() and self.status.config(text=m), None, None))

        def done(res, err):
            if not self._alive():
                return
            self.b_speed.config(state="normal")
            if err:
                self.status.config(text="Teste de velocidade falhou.")
                self.tree.insert("", "end", values=("Velocidade", "FALHOU", f"{err}"), tags=("bad",))
                return
            d, u, lat = res
            self.last_speed = res
            if speed_history is not None:
                # Grava no histórico (velocidade_historico.json) para o gráfico.
                speed_history.record_measurement(d, u, lat)
            self.tree.insert("", "end", tags=("ok",), values=(
                "Velocidade", "OK", f"↓ {d} Mbps   ↑ {u} Mbps   latência {lat} ms"))
            self.status.config(text="Teste de velocidade concluído.")
        self.app.run(lambda: speedtest.run(progress=prog), done)

    def open_speed_history(self):
        if speed_history is None:
            messagebox.showwarning("Histórico de velocidade",
                                   "O módulo do histórico de velocidade não está instalado.",
                                   parent=self)
            return
        speed_history.SpeedHistoryWindow(self, self.app)

    def _write(self, findings):
        self.out.config(state="normal")
        self.out.delete("1.0", "end")
        if not findings:
            self.out.insert("end", "✔ Nenhum problema encontrado nas páginas verificadas.\n"
                            "(É uma verificação por heurística: confira também no painel do modem.)", "ok")
        for level, msg in findings:
            self.out.insert("end", f"[{level.upper()}] ", level)
            self.out.insert("end", msg + "\n\n")
        self.out.config(state="disabled")

    def run_security(self):
        m = self.app.modem
        self.b_sec.config(state="disabled")
        self.status.config(text="Verificando páginas do modem...")

        def work():
            base = list(getattr(self.app, "pwd_findings", []))
            if getattr(m, "custom", False):  # driver com telas próprias: não há HTML para ler
                return base
            return base + [f for f in security.run_audit(m) if f not in base]

        def done(res, err):
            if not self._alive():
                return
            self.b_sec.config(state="normal")
            if err:
                self.status.config(text=f"Erro: {err}")
                return
            self.last_findings = res
            self._write(res)
            self.status.config(text=f"{len(res)} ponto(s) de atenção.")
        self.app.run(work, done)

    def reboot(self):
        m, host = self.app.modem, self.app.host.get().strip()
        if not messagebox.askyesno(
                "Reiniciar modem", "Reiniciar o modem agora?\nA internet cai por alguns minutos "
                "e todos os aparelhos serão desconectados.", parent=self):
            return
        self.b_boot.config(state="disabled")
        self.status.config(text="Enviando comando de reinício...")

        def work():
            m.reboot()
            return wait_reboot(host)

        def done(back, err):
            if not self._alive():
                return
            self.b_boot.config(state="normal")
            if err:
                self.status.config(text="Não foi possível reiniciar.")
                messagebox.showerror("Reiniciar modem", str(err), parent=self)
                return
            self.status.config(text="Modem voltou." if back else "O modem demorou a voltar.")
            messagebox.showinfo("Reiniciar modem",
                                "O modem reiniciou e já responde. Conecte-se novamente (a sessão expirou)."
                                if back else "Enviei o reinício, mas o modem ainda não respondeu. "
                                "Aguarde mais um pouco e use 'Testar conexão'.", parent=self)
            if back:
                self.app.disconnect()
        self.app.run(work, done)
