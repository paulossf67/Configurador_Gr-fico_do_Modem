"""Backup e restauração dos valores de um formulário (sem depender do Tkinter)."""
import json
import time
from pathlib import Path

PASSWORD_MASK = "***"


def snapshot_form(form):
    """Valores originais de um formulário, prontos para gravar em JSON.

    Checkbox vira bool (marcado ou não), radio guarda a opção marcada e
    senhas são mascaradas: o backup nunca contém senhas.
    """
    out = {}
    for f in form.fields:
        if f.kind == "password":
            out[f.name] = PASSWORD_MASK
        elif f.kind == "checkbox":
            out[f.name] = bool(f.checked)
        elif f.kind == "radio":
            out.setdefault(f.name, "")
            if f.checked:
                out[f.name] = f.value
        else:
            out[f.name] = f.value
    return out


def write_backup(folder, page, form_index, form):
    """Grava o backup e devolve o caminho. Levanta OSError se não gravar."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = Path(page.split("?")[0]).stem
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{stem}-f{form_index + 1}.json"
    data = {"pagina": page, "formulario": form_index,
            "valores_originais": snapshot_form(form)}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def coerce_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str):  # backups antigos guardavam o valor de envio ("on")
        return v.lower() in ("on", "1", "true", "sim", "checked")
    return bool(v)
