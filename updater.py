"""Verificação de nova versão pelo GitHub Releases (só quando o usuário pede)."""
import json
import re
import urllib.request

API = "https://api.github.com/repos/{repo}/releases/latest"
_REPO_RE = re.compile(r"^[A-Za-z0-9][\w.\-]*/[A-Za-z0-9][\w.\-]*$")


def parse_version(text):
    """'v1.6.0' -> (1, 6, 0). Devolve () se não for versão."""
    m = re.search(r"(\d+(?:\.\d+){0,3})", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def is_newer(latest, current):
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and bool(b) and a > b


def valid_repo(repo):
    return bool(_REPO_RE.match(repo or ""))


def check(repo, current, timeout=10):
    """(nova_versao, url) se houver atualização; (None, None) se não houver."""
    if not valid_repo(repo):
        raise ValueError("Repositório inválido. Use o formato usuario/repositorio.")
    req = urllib.request.Request(API.format(repo=repo), headers={
        "User-Agent": "ConfiguradorModem", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        data = json.loads(r.read().decode("utf-8"))
    tag = data.get("tag_name", "")
    if is_newer(tag, current):
        return tag, data.get("html_url", "")
    return None, None
