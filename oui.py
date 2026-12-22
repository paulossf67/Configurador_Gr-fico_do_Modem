"""Fabricante de um aparelho a partir do endereço MAC (prefixo OUI).

Duas fontes:
  * uma lista pequena embutida (só prefixos conhecidos com certeza);
  * o arquivo oui.csv do IEEE, que o botão "Atualizar fabricantes" baixa
    para a pasta de dados do programa (muito mais completo).
MAC "privado" (bit de administração local ligado) é o que celulares
modernos usam para não serem rastreados: não tem fabricante.
"""
import csv
import logging
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

IEEE_URL = "https://standards-oui.ieee.org/oui/oui.csv"

BUILTIN = {
    "B827EB": "Raspberry Pi", "DCA632": "Raspberry Pi", "E45F01": "Raspberry Pi",
    "000C29": "VMware", "005056": "VMware", "080027": "VirtualBox",
    "00155D": "Microsoft (Hyper-V)",
}

_cache = None


def _data_file():
    from profiles import _fallback_data_dir  # noqa: PLC0415 (evita import circular)
    return _fallback_data_dir() / "oui.csv"


def _load():
    global _cache
    if _cache is not None:
        return _cache
    table = dict(BUILTIN)
    try:
        with open(_data_file(), encoding="utf-8", newline="") as fh:
            rd = csv.reader(fh)
            next(rd, None)
            for row in rd:
                if len(row) >= 3 and len(row[1]) == 6:
                    table[row[1].upper()] = row[2].strip()
    except (OSError, ImportError, csv.Error, UnicodeDecodeError) as e:
        # CSV corrompido (ex.: bytes inválidos em UTF-8): cai para a lista embutida
        logger.debug("Sem oui.csv local: %s", e)
    _cache = table
    return table


STALE_DAYS = 90


def data_age_days(now=None):
    """Idade (em dias) do oui.csv baixado, ou None se ainda não foi baixado."""
    import time  # noqa: PLC0415
    try:
        mtime = _data_file().stat().st_mtime
    except (OSError, ImportError):
        return None
    return max(0, int(((now or time.time()) - mtime) // 86400))


def is_stale(now=None):
    """True se a lista é só a básica embutida ou tem mais de STALE_DAYS dias."""
    age = data_age_days(now)
    return age is None or age > STALE_DAYS


def status_text(now=None):
    age = data_age_days(now)
    if age is None:
        return "Lista básica embutida (poucos fabricantes). Clique em Atualizar para baixar a completa."
    if age > STALE_DAYS:
        return f"Lista de fabricantes com {age} dias: está velha, vale atualizar."
    return f"Lista de fabricantes atualizada há {age} dia(s)."


def is_private(mac):
    """True se o MAC é aleatório/privado (bit de administração local)."""
    try:
        return bool(int(mac.replace(":", "").replace("-", "")[:2], 16) & 0x02)
    except ValueError:
        return False


def vendor(mac):
    """Nome do fabricante, 'MAC privado' ou '' se desconhecido."""
    clean = (mac or "").replace(":", "").replace("-", "").upper()
    if len(clean) < 6 or not all(c in "0123456789ABCDEF" for c in clean[:6]):
        return ""
    if is_private(mac):
        return "MAC privado (celular/PC)"
    return _load().get(clean[:6], "")


MAX_OUI_BYTES = 60 * 1024 * 1024  # 60 MB: o oui.csv do IEEE tem ~30-40 MB


def update_from_ieee(timeout=30):
    """Baixa o oui.csv do IEEE. Devolve a quantidade de fabricantes.

    Recusa downloads acima de 60 MB e só substitui o arquivo bom se o
    conteúdo baixado parecer mesmo o oui.csv do IEEE (cabeçalho esperado):
    um download truncado ou uma página de portal cativo não pode estragar
    a base local. Levanta ValueError se o conteúdo for inválido.
    """
    global _cache
    req = urllib.request.Request(IEEE_URL, headers={"User-Agent": "ConfiguradorModem"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        data = r.read(MAX_OUI_BYTES + 1)
    if len(data) > MAX_OUI_BYTES:
        raise ValueError("O arquivo oui.csv do IEEE é maior que 60 MB; download recusado.")
    try:
        first_line = data.split(b"\n", 1)[0].decode("utf-8")
    except UnicodeDecodeError as e:
        raise ValueError("O arquivo baixado não é um CSV válido (não é UTF-8).") from e
    if "Registry" not in first_line or "Assignment" not in first_line:
        raise ValueError("O arquivo baixado não parece o oui.csv do IEEE "
                         "(cabeçalho diferente do esperado).")
    path = _data_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(path) + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    _cache = None
    return len(_load())
