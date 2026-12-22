"""Configurações do usuário (config.json) e senhas no Gerenciador de Credenciais."""
import json
import os
from pathlib import Path

try:  # opcional: guarda senhas no Gerenciador de Credenciais do Windows
    import keyring
except ImportError:  # sem keyring o programa não oferece "lembrar senha"
    keyring = None  # type: ignore[assignment]
KEYRING_SERVICE = "ConfiguradorModem"

SETTINGS = Path(os.environ.get("APPDATA", Path.home())) / "ConfiguradorModem" / "config.json"


def load_settings():
    """Devolve o dict de configurações, ou {} se não houver ou estiver inválido.

    Um config.json com JSON válido que não seja um objeto (ex.: [] ou "x")
    também devolve {}, para não quebrar a inicialização do programa.
    """
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(data):
    """Mescla com o conteúdo atual do arquivo antes de gravar, para uma
    gravação não apagar o que outra parte guardou (tema, conexões...).
    A senha nunca é gravada aqui: vai para o Gerenciador de Credenciais."""
    try:
        merged = load_settings()
        merged.update(data)
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def remove_settings(keys):
    """Apaga chaves do config.json (save_settings só mescla, nunca remove)."""
    try:
        data = load_settings()
        for k in keys:
            data.pop(k, None)
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
