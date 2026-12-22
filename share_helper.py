"""Ajuda com conexões e compartilhamentos na rede local.

Parte sem Tkinter (testável): detectar quem compartilha pastas/impressoras,
listar os compartilhamentos, diagnosticar por que um aparelho não conecta e
montar o passo a passo para reservar um IP fixo no modem.

Nada aqui pede ou guarda senha: se o aparelho exigir usuário e senha, o
Windows pergunta sozinho ao abrir o caminho \\\\IP.
"""
import ipaddress
import logging
import os
import re
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from tkinter import messagebox, ttk

import devices
import ui_style

logger = logging.getLogger(__name__)
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Porta -> o que ela indica.
SHARE_PORTS = {445: "Pastas (SMB)", 139: "Pastas (NetBIOS)", 631: "Impressora (IPP)",
               9100: "Impressora (RAW)", 515: "Impressora (LPD)"}

# Código de erro do `net view` -> explicação em português.
NET_ERRORS = {
    5: "Acesso negado: o aparelho exige usuário e senha. Abra o caminho no Explorer e informe-os.",
    53: "Caminho de rede não encontrado: o compartilhamento de arquivos está desligado no aparelho "
        "ou a descoberta de rede está bloqueada.",
    67: "Nome de rede não encontrado.",
    1219: "Conflito de credenciais: já existe outra conexão com este aparelho usando outro usuário. "
          "Feche-a (net use \\\\IP /delete) e tente de novo.",
    1231: "Rede inacessível: confira se o aparelho está ligado e na mesma rede.",
}


# ---------- compartilhamentos ----------
def probe(ip, timeout=0.8):
    """Portas de compartilhamento abertas no aparelho: {porta: aberta?}."""
    with ThreadPoolExecutor(max_workers=len(SHARE_PORTS)) as ex:
        res = list(ex.map(lambda p: devices._try_port(ip, p, timeout), SHARE_PORTS))
    return dict(zip(SHARE_PORTS, res))


def shares_kind(open_ports):
    """Resumo: 'pastas', 'impressora', 'ambos' ou ''."""
    folders = bool(open_ports.get(445) or open_ports.get(139))
    printer = any(open_ports.get(p) for p in (631, 9100, 515))
    return "ambos" if folders and printer else "pastas" if folders else "impressora" if printer else ""


def unc(ip, share=None):
    return f"\\\\{ip}" + (f"\\{share}" if share else "")


def _decode(raw):
    for enc in ("utf-8", "cp850"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp850", errors="replace")


def parse_net_view(text):
    """Lê a saída do `net view \\\\IP /all`. Devolve [(nome, 'disco'|'impressora')].

    Compartilhamentos administrativos (terminam em $) ficam de fora.
    """
    out, in_table = [], False
    for line in text.splitlines():
        if re.match(r"^-{5,}\s*$", line.strip()):
            in_table = True
            continue
        if not in_table:
            continue
        if not line.strip():
            break
        cols = re.split(r"\s{2,}", line.strip())
        if len(cols) < 2 or cols[0].endswith("$"):
            continue
        kind = cols[1].lower()
        if kind.startswith(("disk", "disco")):
            out.append((cols[0], "disco"))
        elif kind.startswith(("print", "impress")):
            out.append((cols[0], "impressora"))
    return out


def explain_net_error(text, returncode=1):
    m = re.search(r"(?:erro de sistema|system error)\s+(\d+)", text, re.I)
    code = int(m.group(1)) if m else None
    return NET_ERRORS.get(code, f"O Windows não conseguiu listar (código {code or returncode}).")


def list_shares(ip, run=subprocess.run):
    """(compartilhamentos, erro). Só Windows; `run` existe para os testes."""
    if sys.platform != "win32":
        return [], "Listar compartilhamentos só funciona no Windows."
    try:
        p = run(["net", "view", unc(ip), "/all"], capture_output=True, timeout=15,
                creationflags=_NOWIN)
    except (OSError, subprocess.SubprocessError) as e:
        return [], f"Não foi possível executar o comando: {e}"
    text = _decode((p.stdout or b"") + (p.stderr or b""))
    if p.returncode != 0:
        return [], explain_net_error(text, p.returncode)
    return parse_net_view(text), ""


def open_path(path):
    """Abre \\\\IP ou \\\\IP\\pasta no Explorer."""
    if sys.platform == "win32":
        os.startfile(path)
    else:
        raise OSError("Abrir caminhos de rede só funciona no Windows.")


# ---------- diagnóstico ----------
@dataclass
class Check:
    name: str
    status: str   # "ok" | "warn" | "fail" | "info"
    detail: str
    hint: str = ""


def network_profile(run=subprocess.run):
    """Categoria da rede atual no Windows ('Public', 'Private', ...) ou ''."""
    if sys.platform != "win32":
        return ""
    try:
        p = run(["powershell", "-NoProfile", "-Command",
                 "(Get-NetConnectionProfile | Select-Object -First 1).NetworkCategory"],
                capture_output=True, text=True, errors="replace", timeout=10, creationflags=_NOWIN)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (p.stdout or "").strip()


def diagnose(ip, *, ping, probe_fn=None, local_net=None, profile_fn=None,
             shares_fn=None, name_fn=None):
    """Roda as verificações e devolve uma lista de Check. Tudo é injetável."""
    probe_fn = probe_fn or probe
    profile_fn = profile_fn or network_profile
    shares_fn = shares_fn or list_shares
    name_fn = name_fn or devices.netbios_name
    checks = []
    alive = ping(ip)
    checks.append(Check("Aparelho responde", "ok" if alive else "fail",
                        "Respondeu ao ping." if alive else "Não respondeu ao ping.",
                        "" if alive else "Confira se está ligado e na mesma rede/Wi-Fi. "
                        "Alguns aparelhos bloqueiam ping; veja as portas abaixo."))
    if local_net is not None:
        try:
            same = ipaddress.ip_address(ip) in local_net
        except ValueError:
            same = True
        checks.append(Check("Mesma rede", "ok" if same else "warn",
                            f"Seu PC está em {local_net}." if same
                            else f"{ip} está fora da sua rede ({local_net}).",
                            "" if same else "Pode haver outro roteador ou rede de convidados no meio. "
                            "Compartilhamento do Windows costuma não atravessar roteadores."))
    ports = probe_fn(ip)
    smb = ports.get(445)
    checks.append(Check("Porta 445 (pastas)", "ok" if smb else "fail",
                        "Aberta." if smb else "Fechada ou bloqueada.",
                        "" if smb else "O aparelho não oferece pastas, o compartilhamento está desligado "
                        "ou o firewall dele bloqueia. No PC dele, ative 'Compartilhamento de arquivos'."))
    printers = [SHARE_PORTS[p] for p in (631, 9100, 515) if ports.get(p)]
    checks.append(Check("Impressora", "ok" if printers else "info",
                        ", ".join(printers) if printers else "Nenhuma porta de impressão aberta."))
    profile = profile_fn()
    if profile:
        public = profile.lower() == "public"
        checks.append(Check("Perfil de rede do seu PC", "warn" if public else "ok",
                            f"Rede classificada como: {profile}.",
                            "Perfil Público esconde seu PC e bloqueia o compartilhamento. Em Configurações > "
                            "Rede e Internet, mude para 'Particular'." if public else ""))
    name = name_fn(ip)
    checks.append(Check("Nome na rede", "ok" if name else "info",
                        name or "Sem nome NetBIOS (use o IP para abrir)."))
    if smb:
        shares, err = shares_fn(ip)
        if err:
            checks.append(Check("Listar pastas", "warn", err))
        else:
            checks.append(Check("Listar pastas", "ok" if shares else "info",
                                f"{len(shares)} compartilhamento(s)." if shares
                                else "Nenhum compartilhamento visível."))
    return checks


def summarize(checks):
    """Frase final: o que provavelmente está errado."""
    fails = [c for c in checks if c.status == "fail"]
    warns = [c for c in checks if c.status == "warn"]
    if not fails and not warns:
        return "Tudo certo: o aparelho está acessível para compartilhamento."
    first = (fails or warns)[0]
    return f"Provável causa: {first.name}. {first.hint or first.detail}"


# ---------- IP fixo (reserva de DHCP) ----------
def reservation_text(ip, mac, gateway):
    """Passo a passo para fixar o IP deste aparelho no modem."""
    where = f"http://{gateway}/" if gateway else "a página do modem"
    return (
        f"Para o aparelho {mac} sempre receber {ip}:\n\n"
        f"1. Abra {where} e entre com o usuário e a senha do modem.\n"
        "2. Procure por 'DHCP', 'Reserva de IP', 'IP estático' ou 'Vincular IP/MAC' "
        "(em LAN ou Rede Local).\n"
        f"3. Adicione uma reserva com o MAC {mac} e o IP {ip}.\n"
        "4. Salve e reinicie o aparelho (ou desligue e ligue o Wi-Fi dele).\n\n"
        "Dica: escolha um IP fora da faixa que o DHCP distribui, ou use o que ele já tem, "
        "para não haver conflito. Assim os atalhos \\\\IP de pastas e impressoras não quebram."
    )


GUIDE = """COMO COMPARTILHAR E CONECTAR NA REDE (Windows)

Compartilhar uma pasta
1. Clique com o botão direito na pasta > Propriedades > Compartilhamento > Compartilhamento Avançado.
2. Marque 'Compartilhar esta pasta' e, em Permissões, escolha quem pode ler ou alterar.
3. Em Configurações > Rede e Internet, deixe a rede como 'Particular'.
4. Painel de Controle > Central de Rede > Configurações de compartilhamento: ative a
   'Descoberta de rede' e o 'Compartilhamento de arquivos e impressoras'.

Acessar uma pasta de outro aparelho
- Abra o Explorer e digite \\\\IP na barra (ex.: \\\\192.168.0.20). Se pedir senha, use o usuário e a
  senha da conta do outro computador.
- Para ficar fixo: botão direito em 'Este Computador' > 'Mapear unidade de rede'.

Impressora compartilhada
- No computador que tem a impressora: Propriedades da impressora > Compartilhamento.
- No outro: digite \\\\IP-DO-COMPUTADOR no Explorer e dê dois cliques na impressora.
- Impressoras de rede com Wi-Fi costumam aceitar o IP direto (porta 9100 ou IPP).

Se não conecta
- Confira se os dois estão na mesma rede (Wi-Fi de convidados costuma isolar os aparelhos).
- Use a aba 'Diagnóstico': ela testa ping, porta 445, perfil da rede e lista as pastas.
- Mantenha o IP do aparelho fixo (aba 'IP fixo') para o caminho \\\\IP não mudar.
"""


# ---------- janela ----------
class ShareWindow(tk.Toplevel):
    """Janela com 4 abas: pastas/impressoras, diagnóstico, IP fixo e guia."""

    def __init__(self, master, row, gateway="", local_net=None, ping=None):
        super().__init__(master)
        self.row = row
        self.ip = row["ip"]
        self.mac = row.get("mac", "")
        self.gateway = gateway
        self._local_net = local_net
        self._ping = ping
        self.title(f"Conexões e compartilhamentos — {self.ip}")
        self.geometry("720x520")
        self.minsize(600, 420)
        ui_style.apply_style(self)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=8)
        self._build_shares()
        self._build_diag()
        self._build_ip()
        self._build_guide()

    # --- thread simples: roda `work` fora da UI e entrega em `done` na UI ---
    def _bg(self, work, done):
        box = {}

        def run():
            try:
                box["v"] = work()
            except Exception as e:  # o erro volta para a tela; não derruba a thread
                logger.exception("Falha em tarefa de compartilhamento")
                box["e"] = e

        t = threading.Thread(target=run, daemon=True)
        t.start()

        def poll():
            if not self.winfo_exists():
                return
            if t.is_alive():
                self.after(120, poll)
            elif "e" in box:
                done(None, box["e"])
            else:
                done(box["v"], None)
        self.after(120, poll)

    # --- aba 1: pastas e impressoras ---
    def _build_shares(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text="Pastas e impressoras")
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        self.btn_find = ttk.Button(bar, text="Procurar compartilhamentos", style="Accent.TButton",
                                   command=self.find_shares)
        self.btn_find.pack(side="left")
        ttk.Button(bar, text="Abrir \\\\" + self.ip, command=lambda: self._open(unc(self.ip))).pack(
            side="left", padx=6)
        self.shares_info = ttk.Label(f, text="Clique em Procurar.", style="Muted.TLabel", wraplength=640)
        self.shares_info.pack(fill="x", pady=6)
        self.shares_tree = ttk.Treeview(f, columns=("nome", "tipo"), show="headings", height=10)
        self.shares_tree.heading("nome", text="Compartilhamento")
        self.shares_tree.heading("tipo", text="Tipo")
        self.shares_tree.column("nome", width=360)
        self.shares_tree.column("tipo", width=120)
        self.shares_tree.pack(fill="both", expand=True)
        self.shares_tree.bind("<Double-1>", lambda _e: self.open_selected())
        bot = ttk.Frame(f)
        bot.pack(fill="x", pady=(6, 0))
        ttk.Button(bot, text="Abrir selecionado", command=self.open_selected).pack(side="left")
        ttk.Button(bot, text="Copiar caminho", command=self.copy_selected).pack(side="left", padx=6)

    def find_shares(self):
        self.btn_find.config(state="disabled")
        self.shares_info.config(text="Procurando...")
        self.shares_tree.delete(*self.shares_tree.get_children())

        def work():
            return probe(self.ip), *list_shares(self.ip)
        self._bg(work, self._shares_done)

    def _shares_done(self, res, err):
        self.btn_find.config(state="normal")
        if err:
            self.shares_info.config(text=f"Erro: {err}")
            return
        ports, shares, msg = res
        kind = shares_kind(ports)
        for name, tipo in shares:
            self.shares_tree.insert("", "end", values=(name, tipo))
        if shares:
            self.shares_info.config(text=f"{len(shares)} compartilhamento(s) encontrado(s).")
        elif kind:
            what = {"pastas": "pastas", "impressora": "impressora", "ambos": "pastas e impressora"}[kind]
            extra = f" {msg}" if msg else ""
            self.shares_info.config(text=f"O aparelho oferece {what}, mas a lista não veio.{extra}")
        else:
            self.shares_info.config(text="Nenhum serviço de pastas ou impressora respondeu. "
                                         "Veja a aba Diagnóstico.")

    def _selected_share(self):
        sel = self.shares_tree.selection()
        return self.shares_tree.item(sel[0], "values")[0] if sel else None

    def open_selected(self):
        name = self._selected_share()
        if name:
            self._open(unc(self.ip, name))

    def copy_selected(self):
        name = self._selected_share()
        path = unc(self.ip, name) if name else unc(self.ip)
        self.clipboard_clear()
        self.clipboard_append(path)
        self.shares_info.config(text=f"{path} copiado.")

    def _open(self, path):
        try:
            open_path(path)
        except OSError as e:
            messagebox.showerror("Não abriu", str(e), parent=self)

    # --- aba 2: diagnóstico ---
    def _build_diag(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text="Diagnóstico")
        self.btn_diag = ttk.Button(f, text="Diagnosticar conexão", style="Accent.TButton",
                                   command=self.run_diag)
        self.btn_diag.pack(anchor="w")
        self.diag_summary = ttk.Label(f, text="", wraplength=640, font=ui_style._font(10, bold=True))
        self.diag_summary.pack(fill="x", pady=6)
        self.diag_text = tk.Text(f, height=16, wrap="word", state="disabled")
        self.diag_text.pack(fill="both", expand=True)

    def run_diag(self):
        self.btn_diag.config(state="disabled")
        self.diag_summary.config(text="Testando...")
        import netscan  # aqui dentro: netscan também importa este módulo
        ping = self._ping or netscan._ping
        self._bg(lambda: diagnose(self.ip, ping=ping, local_net=self._local_net), self._diag_done)

    def _diag_done(self, checks, err):
        self.btn_diag.config(state="normal")
        if err:
            self.diag_summary.config(text=f"Erro no diagnóstico: {err}")
            return
        icon = {"ok": "✔", "warn": "⚠", "fail": "✖", "info": "•"}
        self.diag_summary.config(text=summarize(checks))
        self.diag_text.config(state="normal")
        self.diag_text.delete("1.0", "end")
        for c in checks:
            self.diag_text.insert("end", f"{icon[c.status]} {c.name}: {c.detail}\n")
            if c.hint:
                self.diag_text.insert("end", f"    → {c.hint}\n")
        self.diag_text.config(state="disabled")

    # --- aba 3: IP fixo ---
    def _build_ip(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text="IP fixo")
        t = tk.Text(f, height=14, wrap="word")
        t.insert("1.0", reservation_text(self.ip, self.mac or "(MAC desconhecido)", self.gateway))
        t.config(state="disabled")
        t.pack(fill="both", expand=True)
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(6, 0))
        ttk.Button(bar, text="Copiar IP", command=lambda: self._copy(self.ip)).pack(side="left")
        ttk.Button(bar, text="Copiar MAC", command=lambda: self._copy(self.mac)).pack(side="left", padx=6)
        if self.gateway:
            ttk.Button(bar, text="Abrir página do modem",
                       command=lambda: webbrowser.open(f"http://{self.gateway}/")
                       ).pack(side="left")

    def _copy(self, value):
        self.clipboard_clear()
        self.clipboard_append(value)

    # --- aba 4: guia ---
    def _build_guide(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text="Guia")
        t = tk.Text(f, wrap="word")
        t.insert("1.0", GUIDE)
        t.config(state="disabled")
        t.pack(fill="both", expand=True)
