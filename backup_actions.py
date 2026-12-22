"""Backup, restauração e validação ao salvar (métodos da janela principal)."""
import json
import logging
import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import backup
import settings_ui
from backups_ui import BackupManager, latest_for_page
from profiles import backups_dir

logger = logging.getLogger(__name__)


class BackupMixin:
    """Backup/restauração dos valores dos formulários do modem."""

    def save_backup(self, fi):
        """Guarda os valores originais da página antes de alterar.

        Retorna o caminho do backup, ou None se não conseguir gravar
        (nesse caso o salvamento continua e só avisa no status).
        """
        try:
            folder = backups_dir()
            return backup.write_backup(folder, self.page, fi, self.forms[fi],
                                      keep=settings_ui.get_option("backups_manter"))
        except OSError as e:
            logger.warning("Não foi possível gravar o backup: %s", e)
            return None

    def restore_backup(self, path=None):
        if not self.modem:
            messagebox.showwarning("Sem conexão", "Conecte-se ao modem antes de restaurar um backup.")
            return
        try:
            folder = backups_dir()
        except OSError as e:
            logger.warning("Não foi possível abrir a pasta de backups: %s", e)
            messagebox.showerror("Backup", "Não consegui abrir a pasta de backups.")
            return
        if path is None:
            path = filedialog.askopenfilename(
                title="Escolher backup", initialdir=str(folder),
                filetypes=[("Backup JSON", "*.json"), ("Todos os arquivos", "*.*")])
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            logger.warning("Backup inválido (%s): %s", path, e)
            messagebox.showerror("Backup inválido", "Não consegui ler este arquivo como backup.\n"
                                 "Escolha um arquivo .json da pasta de backups.")
            return
        # Formato genérico: {"pagina": ..., "valores_originais": {...}}
        if isinstance(data, dict) and isinstance(data.get("valores_originais"), dict):
            if not self.forms:
                messagebox.showwarning("Sem página", "Abra uma página com campos editáveis antes de restaurar.")
                return
            if data.get("pagina") and data["pagina"] != self.page:
                messagebox.showwarning("Outra página", "Este backup é de outra página "
                                       f"({data['pagina']}). Abra essa página no menu e restaure de novo.")
                return
            vals = data["valores_originais"]
            only_fi = data.get("formulario")  # backups antigos não têm: vale p/ todos
            filled = 0
            for (fi, name), var in list(self.vars.items()):
                if only_fi is not None and fi != only_fi:
                    continue
                if name not in vals or vals[name] == backup.PASSWORD_MASK:
                    continue  # senha nunca é restaurada (o backup não a guarda)
                v = vals[name]
                try:
                    if isinstance(var, tk.BooleanVar):
                        var.set(backup.coerce_bool(v))
                    else:
                        var.set(str(v))
                    filled += 1
                except tk.TclError:
                    continue
            messagebox.showinfo("Backup restaurado",
                                f"{filled} campo(s) preenchido(s) com o backup.\n"
                                "Confira os valores e clique em 'Salvar alterações' para enviar ao modem.")
            return
        # Formato Intelbras: lista de redes [{"ssid": ..., "enabled": ..., "broadcast": ...}]
        if isinstance(data, list) and data and isinstance(data[0], dict) and "ssid" in data[0]:
            if not getattr(self.modem, "custom", False):
                messagebox.showerror("Backup inválido",
                                     "Este backup é de rede Wi-Fi Intelbras e o modem atual não é Intelbras.")
                return
            modem = self.modem

            def work():
                nets = modem.wifi()
                by_id = {n.get("id"): n for n in nets}
                by_banda = {n.get("banda"): n for n in nets}
                changed = 0
                for b in data:
                    cur = by_id.get(b.get("id")) or by_banda.get(b.get("banda"))
                    if cur is None:
                        continue
                    modem.set_wifi(cur, ssid=b.get("ssid", cur.get("ssid")),
                                   enabled=b.get("enabled", cur.get("enabled")),
                                   broadcast=b.get("broadcast", cur.get("broadcast")))
                    changed += 1
                if changed:
                    modem.apply()
                return changed

            def done(n, err):
                if err:
                    self.status.set("Erro ao restaurar.")
                    logger.error("Erro ao restaurar backup Intelbras: %s", err)
                    messagebox.showerror("Erro", str(err))
                else:
                    self.status.set("Backup restaurado.")
                    messagebox.showinfo("Backup restaurado",
                                        f"{n} rede(s) restaurada(s).\n"
                                        "A senha do Wi-Fi NÃO foi restaurada: o backup não guarda senhas.")
            self.run(work, done)
            return
        messagebox.showerror("Backup inválido", "O arquivo não é um backup válido do Configurador.\n"
                             "Escolha um arquivo .json da pasta de backups.")

    def undo_last(self):
        """Volta os campos da página aberta para o último backup dela."""
        if not self.modem or not self.forms:
            messagebox.showinfo("Desfazer", "Abra uma página com campos editáveis primeiro.")
            return
        try:
            folder = backups_dir()
        except OSError as e:
            logger.warning("Não foi possível abrir a pasta de backups: %s", e)
            messagebox.showinfo("Desfazer", "Não consegui abrir a pasta de backups.")
            return
        path = latest_for_page(folder, self.page)
        if not path:
            messagebox.showinfo("Desfazer", "Ainda não há backup desta página.")
            return
        self.restore_backup(str(path))

    def open_backups(self):
        try:
            BackupManager(self, self, backups_dir())
        except OSError as e:
            logger.warning("Não foi possível abrir a pasta de backups: %s", e)
            messagebox.showerror("Backups", "Não consegui abrir a pasta de backups.")

    def _diff_text(self, changed):
        """Linhas 'campo: antes → depois' (senhas mascaradas), no máximo 12."""
        lines = []
        for fi, form, values in changed:
            orig = self._form_original_values(fi, form)
            for f in form.fields:
                if f.kind == "hidden":
                    continue
                old, new = orig.get(f.name, ""), values.get(f.name, "")
                if old == new:
                    continue
                if f.kind == "password":
                    old, new = "••••", "••••"
                elif f.kind == "checkbox":
                    old, new = ("ligado" if old else "desligado"), ("ligado" if new else "desligado")
                name = f.label or f.name
                line = f"• {name}: {old or '(vazio)'} → {new or '(vazio)'}"
                if line not in lines:
                    lines.append(line)
        more = f"\n… e mais {len(lines) - 12}" if len(lines) > 12 else ""
        return "\n".join(lines[:12]) + more

    @staticmethod
    def _validate_wifi(changed):
        """Confere SSID e chave Wi-Fi alterados; devolve a mensagem de erro ou ''."""
        for _fi, form, values in changed:
            for f in form.fields:
                if f.name not in values or values[f.name] == f.value:
                    continue
                n, v = f.name.lower(), values[f.name]
                if "ssid" in n and "hid" not in n and f.kind in ("text", ""):
                    if not v or len(v.encode("utf-8")) > 32:
                        return "O nome da rede (SSID) deve ter de 1 a 32 caracteres."
                elif f.kind == "password" and re.search(r"wpa|psk|wlkey|preshared", n):
                    if v and not 8 <= len(v) <= 63:
                        return "A senha do Wi-Fi (WPA) deve ter de 8 a 63 caracteres."
        return ""
