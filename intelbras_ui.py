"""Telas simples para roteadores Intelbras (usadas pelo app quando o modem é 'custom')."""
import json
import logging
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from profiles import app_dir

try:
    from profiles import backups_dir
except ImportError:  # profiles.py ainda sem backups_dir(): usa a pasta local
    backups_dir = None  # type: ignore[assignment]

from wifiqr import WifiQrWindow, generate_password, print_sheet

logger = logging.getLogger(__name__)


def _backups_folder():
    """Pasta de backups: profiles.backups_dir() quando existir, senão app_dir()/backups."""
    if backups_dir is not None:
        try:
            return Path(backups_dir())
        except Exception:
            logger.warning("Não foi possível obter backups_dir(); usando pasta local.", exc_info=True)
    return app_dir() / "backups"


def _clear(app):
    for w in app.inner.winfo_children():
        w.destroy()
    holder = ttk.Frame(app.inner, padding=8, style="White.TFrame")
    holder.grid(row=0, column=0, sticky="nw")
    return holder


def show(app, view):
    app.btn_save.config(state="disabled")
    app.tabs.select(app.form_tab)
    holder = _clear(app)
    ttk.Label(holder, text="Carregando...").pack()
    fetch = {"wifi": app.modem.wifi, "devices": app.modem.devices,
             "info": app.modem.info, "reboot": lambda: None,
             "daily": app.modem.daily_reboot}
    if view not in fetch:
        app.status.set("Tela desconhecida.")
        messagebox.showerror("Tela desconhecida", f"Não existe a tela '{view}'.")
        return

    def done(data, err):
        if not holder.winfo_exists():
            return
        if err:
            app.status.set("Erro ao carregar.")
            messagebox.showerror("Erro", str(err))
            return
        for w in holder.winfo_children():
            w.destroy()
        handlers = {"wifi": _wifi, "devices": _devices, "info": _info, "reboot": _reboot,
                    "daily": _daily}
        handler = handlers.get(view)
        if handler is None:
            app.status.set("Tela desconhecida.")
            messagebox.showerror("Tela desconhecida", f"Não existe a tela '{view}'.")
            return
        handler(app, holder, data)
        app.status.set("Pronto.")
    app.run(fetch[view], done)


def _info(app, f, data):
    if not isinstance(data, dict):
        data = {}
    ttk.Label(f, text="Informações do aparelho", style="WhiteSection.TLabel").grid(columnspan=2, sticky="w", pady=(0, 6))
    for i, (k, v) in enumerate(data.items(), 1):
        ttk.Label(f, text=k + ":").grid(row=i, column=0, sticky="w", padx=(0, 10), pady=2)
        ttk.Label(f, text="(não informado)" if v is None else str(v)).grid(row=i, column=1, sticky="w")


def _devices(app, f, data):
    if isinstance(data, dict):
        data = [data]
    elif not isinstance(data, list):
        data = []
    ttk.Label(f, text=f"Aparelhos conectados ({len(data)})", style="WhiteSection.TLabel").pack(anchor="w", pady=(0, 6))
    cols = [("nome", "Nome", 160), ("ip", "IP", 110), ("mac", "MAC", 140), ("rede", "Rede", 120), ("sinal", "Sinal (dBm)", 80)]
    frame = ttk.Frame(f)
    frame.pack(fill="both", expand=True)
    tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", height=12)
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    for c, t, w in cols:
        tree.heading(c, text=t)
        tree.column(c, width=w)
    for d in data:
        if not isinstance(d, dict):
            continue
        nome = d.get("custom_hostname") or d.get("hostname") or "(sem nome)"
        tree.insert("", "end", values=(nome, d.get("ip", ""), d.get("mac", ""),
                                       d.get("network", ""), d.get("signalLevel", "")))
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")


def _daily(app, f, data):
    ttk.Label(f, text="Reinício diário automático", style="WhiteSection.TLabel").pack(anchor="w")
    ttk.Label(f, wraplength=420, justify="left", text=(
        "Reiniciar o roteador todo dia, de madrugada, ajuda a mantê-lo estável. "
        "Escolha um horário em que ninguém use a internet.")).pack(anchor="w", pady=8)
    en = tk.BooleanVar(value=bool(data.get("enable")))
    hh = tk.StringVar(value=f"{int(data.get('hour', 3)):02d}")
    mm = tk.StringVar(value=f"{int(data.get('minute', 0)):02d}")
    ttk.Checkbutton(f, text="Reiniciar diariamente", variable=en).pack(anchor="w")
    row = ttk.Frame(f)
    row.pack(anchor="w", pady=6)

    def _spin_ok(value, lo, hi):
        """Rejeita já na digitação valores fora da faixa (vazio é permitido, o save valida)."""
        if value == "":
            return True
        if not value.isdigit():
            return False
        return lo <= int(value) <= hi

    ttk.Label(row, text="Horário:").pack(side="left")
    vcmd_h = (f.register(lambda v: _spin_ok(v, 0, 23)), "%P")
    vcmd_m = (f.register(lambda v: _spin_ok(v, 0, 59)), "%P")
    ttk.Spinbox(row, from_=0, to=23, width=3, format="%02.0f", textvariable=hh, wrap=True,
                validate="key", validatecommand=vcmd_h).pack(side="left", padx=4)
    ttk.Label(row, text=":").pack(side="left")
    ttk.Spinbox(row, from_=0, to=59, width=3, format="%02.0f", textvariable=mm, wrap=True,
                validate="key", validatecommand=vcmd_m).pack(side="left", padx=4)

    def save():
        try:
            h, m = int(hh.get()), int(mm.get())
            assert 0 <= h <= 23 and 0 <= m <= 59
        except (ValueError, AssertionError):
            messagebox.showwarning("Horário inválido", "Use hora de 0 a 23 e minuto de 0 a 59.")
            return

        def done(_r, err):
            if err:
                messagebox.showerror("Erro", str(err))
            else:
                app.status.set("Reinício diário salvo.")
                messagebox.showinfo("Pronto", "Configuração salva.")
        app.run(lambda: app.modem.set_daily_reboot(en.get(), h, m), done)
    ttk.Button(f, text="Salvar", command=save, style="Accent.TButton").pack(anchor="w", pady=6)


def _reboot(app, f, _data):
    ttk.Label(f, text="Reiniciar o roteador", style="WhiteSection.TLabel").pack(anchor="w")
    ttk.Label(f, wraplength=420, justify="left", text=(
        "A internet e o Wi-Fi ficam fora do ar por cerca de 1 a 2 minutos. "
        "Todos os aparelhos serão desconectados.")).pack(anchor="w", pady=8)

    def go():
        if not messagebox.askyesno("Confirmar", "Reiniciar o roteador agora?"):
            return

        def done(_r, err):
            if err:
                messagebox.showerror("Erro", str(err))
            else:
                app.disconnect()
                messagebox.showinfo("Reiniciando", "Comando enviado. Aguarde cerca de 2 minutos e conecte novamente.")
        app.run(app.modem.reboot, done)
    ttk.Button(f, text="Reiniciar agora", command=go, style="Danger.TButton").pack(anchor="w")


def _wifi(app, f, nets):
    ttk.Label(f, text="Redes Wi-Fi", style="WhiteSection.TLabel").pack(anchor="w", pady=(0, 6))
    if isinstance(nets, dict):
        nets = [nets]
    elif not isinstance(nets, list):
        nets = []
    rows = []
    for net in nets:
        if not isinstance(net, dict):
            continue
        box = ttk.LabelFrame(f, text=f"Rede {net.get('banda', '')}", padding=8,
                             style="Card.TLabelframe")
        box.pack(fill="x", pady=4)
        ssid = tk.StringVar(value=net.get("ssid", ""))
        pwd = tk.StringVar(value=net.get("key_plain", ""))
        en = tk.BooleanVar(value=bool(net.get("enabled", True)))
        vis = tk.BooleanVar(value=bool(net.get("broadcast", True)))
        show_pw = tk.BooleanVar(value=False)
        ttk.Label(box, text="Nome da rede").grid(row=0, column=0, sticky="w")
        ttk.Entry(box, textvariable=ssid, width=32).grid(row=0, column=1, sticky="w", padx=6, pady=2)
        ttk.Label(box, text="Senha").grid(row=1, column=0, sticky="w")
        pe = ttk.Entry(box, textvariable=pwd, width=32, show="*")
        pe.grid(row=1, column=1, sticky="w", padx=6, pady=2)
        ttk.Checkbutton(box, text="Mostrar", variable=show_pw,
                        command=lambda pe=pe, v=show_pw: pe.config(show="" if v.get() else "*")
                        ).grid(row=1, column=2)
        ttk.Checkbutton(box, text="Rede ativada", variable=en).grid(row=2, column=1, sticky="w")
        ttk.Checkbutton(box, text="Nome visível (desmarque para ocultar)", variable=vis).grid(row=3, column=1, sticky="w")
        ttk.Button(box, text="QR Code", command=lambda s=ssid, p=pwd: WifiQrWindow(app, s.get(), p.get())
                   ).grid(row=0, column=2, padx=4)
        ttk.Button(box, text="Gerar senha nova", command=lambda p=pwd, pe=pe, v=show_pw: (
            p.set(generate_password()), v.set(True), pe.config(show=""))).grid(row=2, column=2, padx=4)
        rows.append((net, ssid, pwd, en, vis))

    same = tk.BooleanVar(value=False)
    ttk.Checkbutton(f, text="Usar o mesmo nome e senha nas duas redes (copia da primeira)", variable=same).pack(anchor="w", pady=4)

    def save():
        if same.get() and len(rows) > 1:
            for _n, s, p, *_ in rows[1:]:
                s.set(rows[0][1].get())
                p.set(rows[0][2].get())
        changes = []
        for net, ssid, pwd, en, vis in rows:
            s, p = ssid.get().strip(), pwd.get()
            banda = net.get("banda", "")
            if not s or len(s.encode("utf-8")) > 32:
                messagebox.showwarning("Nome inválido", f"Rede {banda}: o nome deve ter de 1 a 32 caracteres.")
                return
            # A senha só é exigida em rede ativada e com senha. Rede aberta
            # (security/auth da API, ou senha original também vazia) e rede
            # desativada aceitam senha vazia, para não bloquear a troca do SSID.
            orig_pwd = net.get("key_plain", "") or ""
            sec = str(net.get("security") or net.get("auth") or net.get("authMode")
                      or net.get("encryption") or "").lower()
            is_open = any(w in sec for w in ("open", "none", "nopass", "aberta", "sem senha"))
            if p:
                if not 8 <= len(p) <= 63:
                    messagebox.showwarning("Senha inválida", f"Rede {banda}: a senha deve ter de 8 a 63 caracteres.")
                    return
            elif not en.get() or is_open or not orig_pwd:
                pass  # sem senha: rede desativada, aberta, ou senha original já vazia
            else:
                messagebox.showwarning("Senha inválida", f"Rede {banda}: a senha deve ter de 8 a 63 caracteres.")
                return
            if (s, p, en.get(), vis.get()) != (net.get("ssid"), net.get("key_plain"),
                                               bool(net.get("enabled")), bool(net.get("broadcast"))):
                changes.append((net, s, p, en.get(), vis.get()))
        if not changes:
            messagebox.showinfo("Nada a salvar", "Você não alterou nada.")
            return
        extra = "" if app.modem.profile.verified else "\n\n⚠ Perfil experimental."
        if not messagebox.askyesno("Confirmar", "Salvar as alterações de Wi-Fi?\n"
                                   "Se você está conectado por Wi-Fi, a conexão vai cair e será preciso "
                                   "entrar de novo com o novo nome/senha." + extra):
            return
        _backup(app, nets)
        saved = [0]  # redes já gravadas quando um erro interrompe o loop

        def work():
            for net, s, p, e, v in changes:
                # Senha igual à original: passa None para o driver manter o
                # 'key' codificado original (nunca re-codificar "" por acidente).
                pw = None if p == (net.get("key_plain", "") or "") else p
                app.modem.set_wifi(net, ssid=s, password=pw, enabled=e, broadcast=v)
                saved[0] += 1
            app.modem.apply()

        def done(_r, err):
            if err:
                app.status.set("Erro ao salvar.")
                if saved[0]:
                    messagebox.showerror(
                        "Erro ao salvar",
                        f"{err}\n\nAlteração parcial: {saved[0]} de {len(changes)} rede(s) "
                        "já foi(foram) salva(s). O backup do estado anterior está na pasta "
                        f"{_backups_folder()}.")
                else:
                    messagebox.showerror("Erro", str(err))
            else:
                app.status.set("Wi-Fi atualizado.")
                if messagebox.askyesno("Pronto", "Alterações enviadas ao roteador.\n"
                                       "Reconecte seus aparelhos com os novos dados.\n\n"
                                       "Imprimir o QR Code para entregar aos clientes?"):
                    for _net, s, p, *_ in changes:
                        print_sheet(s, p)
        app.status.set("Salvando...")
        app.run(work, done)
    ttk.Button(f, text="Salvar Wi-Fi", command=save, style="Accent.TButton").pack(anchor="w", pady=6)


def _backup(app, nets):
    """Guarda o estado anterior (sem as senhas) na pasta 'backups'.

    Se a pasta não puder ser criada/gravada, só registra no log: o backup
    nunca deve quebrar o salvamento.
    """
    folder = _backups_folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        logger.warning("Não foi possível criar a pasta de backups %s; backup não gravado.",
                       folder, exc_info=True)
        return None
    data = [{k: v for k, v in n.items() if k not in ("key", "key_plain")}
            for n in nets if isinstance(n, dict)]
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-intelbras-wifi.json"
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        logger.warning("Não foi possível gravar o backup %s.", path, exc_info=True)
        return None
    return path
