"""Verificação de segurança do modem (heurística sobre as páginas de configuração).

Lê as páginas que o perfil conhece e procura sinais de risco: Wi-Fi aberto
ou WEP, WPS e UPnP ligados, acesso remoto ligado, senha de acesso padrão.
É um indicativo, não uma auditoria: cada modem usa nomes diferentes.
"""
import re

from modem import parse_forms

CRITICAL, WARN, INFO = "crítico", "atenção", "info"
_ON = {"1", "on", "true", "enable", "enabled", "yes", "sim", "ativado", "ligado"}
_SEC_NAME = re.compile(r"auth|security|encry|wpa|sec_?mode|mode", re.I)
_OPEN = re.compile(r"^(none|open|nenhum[a]?|aberta?|disabled?|desativad[oa])$", re.I)
DEFAULT_PASSWORDS = ("admin", "1234", "12345678", "password", "user", "vivo", "telefonica")


def _selected_text(f):
    for val, text in getattr(f, "options", None) or []:
        if val == f.value:
            return (text or val or "").strip()
    return (f.value or "").strip()


def _is_on(f):
    if f.kind == "checkbox":
        return bool(f.checked)
    if f.kind in ("select", "radio", "text"):
        return (f.value or "").strip().lower() in _ON
    return False


def audit_forms(forms, page=""):
    """Achados (nivel, mensagem) de uma lista de formulários já lidos."""
    out = []
    where = f" (página: {page})" if page else ""
    for form in forms:
        for f in form.fields:
            ident = f"{f.name} {f.label}".lower()
            if f.kind == "password":
                continue
            if f.kind in ("select", "radio") and _SEC_NAME.search(ident):
                txt = _selected_text(f)
                if re.search(r"\bwep\b", txt, re.I):
                    out.append((CRITICAL, f"Wi-Fi com criptografia WEP, que é facilmente quebrada. "
                                          f"Use WPA2 ou WPA3.{where}"))
                elif txt and _OPEN.match(txt) and re.search(r"auth|security|encry", ident):
                    out.append((CRITICAL, f"Wi-Fi sem senha (rede aberta).{where}"))
                elif re.search(r"tkip", txt, re.I) and not re.search(r"aes|ccmp", txt, re.I):
                    out.append((WARN, f"Wi-Fi usa só TKIP; prefira WPA2-AES.{where}"))
            if "wps" in ident and _is_on(f):
                out.append((WARN, f"WPS está ligado: permite ataques de PIN. Desligue se não usar.{where}"))
            if "upnp" in ident and _is_on(f):
                out.append((INFO, f"UPnP está ligado: programas podem abrir portas sozinhos.{where}"))
            if re.search(r"remote|wan.?access|acesso.?remoto|telnet", ident) and _is_on(f):
                out.append((WARN, f"Acesso remoto/Telnet ligado: o painel pode estar exposto à internet.{where}"))
    return out


def password_findings(user, password):
    if user.lower() == "admin" and password.lower() in DEFAULT_PASSWORDS:
        return [(CRITICAL, "A senha de acesso ao painel do modem é a padrão. Troque-a.")]
    if len(password) < 8:
        return [(WARN, "A senha de acesso ao painel é curta (menos de 8 caracteres).")]
    return []


def run_audit(modem, user="", password="", progress=None):
    """Baixa as páginas do modem e junta todos os achados (sem duplicar)."""
    findings = list(password_findings(user, password)) if password else []
    pages = list(modem.pages.items())
    for i, (name, page) in enumerate(pages, 1):
        if progress:
            progress(i, len(pages), name)
        try:
            html = modem.get_cached(page)
        except Exception:  # noqa: BLE001
            continue
        for item in audit_forms(parse_forms(html), name):
            if item not in findings:
                findings.append(item)
    return findings


def password_strength(pw):
    """0 a 4: tamanho e variedade de caracteres."""
    if not pw:
        return 0
    score = (len(pw) >= 8) + (len(pw) >= 12)
    score += (any(c.islower() for c in pw) and any(c.isupper() for c in pw)) \
        + (any(c.isdigit() for c in pw) and any(not c.isalnum() for c in pw))
    if pw.lower() in DEFAULT_PASSWORDS or len(set(pw)) <= 2:
        return 0
    return min(score, 4)
