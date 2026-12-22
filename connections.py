"""Conexões salvas (nome, perfil, IP, usuário) e senha opcional no Windows."""
from tkinter import messagebox, simpledialog

import logging

from profiles import label
from settings_store import KEYRING_SERVICE, keyring, load_settings, save_settings

logger = logging.getLogger(__name__)


class ConnectionsMixin:
    """Métodos da janela principal para as conexões salvas."""

    def _connections(self):
        return load_settings().get("conexoes", [])

    def _refresh_connections(self):
        self.conn_cb.config(values=[c["nome"] for c in self._connections()])

    def save_connection(self):
        host, user = self.host.get().strip(), self.user.get()
        if not host:
            messagebox.showwarning("Salvar conexão", "Informe o IP do modem.")
            return
        name = simpledialog.askstring("Salvar conexão", "Nome para esta conexão (ex.: Casa, Escritório):",
                                      parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        prof = self.current_profile()
        data = load_settings()
        conns = [c for c in data.get("conexoes", []) if c["nome"] != name]
        conns.append({"nome": name, "profile": prof.id, "host": host, "user": user})
        data["conexoes"] = conns
        save_settings(data)
        if keyring is not None:
            if self.remember.get() and self.pwd.get():
                try:
                    keyring.set_password(KEYRING_SERVICE, name, self.pwd.get())
                except Exception as e:  # noqa: BLE001
                    logger.warning("Não foi possível guardar a senha: %s", e)
                    messagebox.showwarning("Senha", "Não consegui guardar a senha no Windows. "
                                           "A conexão foi salva sem ela.")
            else:
                # "Lembrar senha" desmarcado: apaga a senha antiga que
                # estava guardada no Gerenciador de Credenciais.
                try:
                    keyring.delete_password(KEYRING_SERVICE, name)
                except Exception:  # noqa: BLE001
                    pass
        self._refresh_connections()
        self.conn_name.set(name)
        self.status.set(f"Conexão '{name}' salva.")

    def use_saved_connection(self):
        conn = next((c for c in self._connections() if c["nome"] == self.conn_name.get()), None)
        if not conn:
            return
        prof = next((p for p in self.profiles if p.id == conn["profile"]), None)
        if prof:
            self.prof.set(label(prof))
            self.on_profile()
        self.host.set(conn["host"])
        self.user.set(conn["user"])
        self.pwd.set("")
        if keyring is not None:
            try:
                saved = keyring.get_password(KEYRING_SERVICE, conn["nome"])
            except Exception:  # noqa: BLE001
                saved = None
            if saved:
                self.pwd.set(saved)
                self.remember.set(True)

    def delete_connection(self):
        name = self.conn_name.get()
        if not name or not messagebox.askyesno("Excluir conexão", f"Excluir a conexão '{name}'?"):
            return
        data = load_settings()
        data["conexoes"] = [c for c in data.get("conexoes", []) if c["nome"] != name]
        save_settings(data)
        if keyring is not None:
            try:
                keyring.delete_password(KEYRING_SERVICE, name)
            except Exception:  # noqa: BLE001
                pass
        self.conn_name.set("")
        self._refresh_connections()
