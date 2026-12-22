"""Resumo do modem (IP WAN, tempo ligado, firmware) lido da página de status.

Heurístico: cada modem escreve esses dados de um jeito. O que não for
encontrado simplesmente não aparece. Nunca lê números de série.
"""
import re

from modem import html_to_text

_STATUS_WORDS = ("status", "estado", "resumo", "informa", "início", "inicio", "home", "geral")
_PATTERNS = {
    "IP da internet (WAN)": r"(?:IP\s*(?:da\s*)?(?:WAN|Internet|Externo|P[úu]blico)|WAN\s*IP)[^\d]{0,30}(\d{1,3}(?:\.\d{1,3}){3})",
    "Tempo ligado": r"(?:Tempo\s*(?:ligado|de\s*atividade|online|ativo)|Up\s?time)\D{0,12}(\d[\dhms:dias dmin.,]{2,30})",
    "Firmware": r"(?:Vers[ãa]o\s*(?:do\s*)?(?:firmware|software)|Firmware(?:\s*Version)?|Software\s*Version)[^\w\n]{0,6}([A-Za-z0-9._\-]{3,40})",
}


def parse_summary(text):
    out = {}
    for key, pat in _PATTERNS.items():
        m = re.search(pat, text, re.I)
        if m:
            out[key] = m.group(1).strip(" .,")
    return out


def status_pages(modem):
    """Páginas candidatas (nome, caminho): primeiro as de nome 'status', depois a inicial."""
    cands = [(n, p) for n, p in modem.pages.items() if any(w in n.lower() for w in _STATUS_WORDS)]
    start = getattr(modem.profile, "start_page", "")
    if start:
        cands.append(("início", start))
    return cands[:3]


def fetch_summary(modem):
    if getattr(modem, "custom", False):
        return {}
    found = {}
    for _name, page in status_pages(modem):
        try:
            found.update({k: v for k, v in parse_summary(html_to_text(modem.get_cached(page))).items()
                          if k not in found})
        except Exception:  # noqa: BLE001
            continue
        if len(found) == len(_PATTERNS):
            break
    return found
