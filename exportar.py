"""Exporta as páginas do modem para a pasta 'paginas' (somente leitura).

Uso: python exportar.py
Importar este arquivo não conecta ao modem nem pede senha: todo o trabalho
de rede acontece dentro de main().
"""
import getpass
import ipaddress
import re
import sys
from pathlib import Path

from modem import ModemError, detect, make_modem

try:
    from modem import sanitize_html
except ImportError:  # modem.sanitize_html ainda não existe: fallback mínimo
    def sanitize_html(html):
        """Fallback: mascara valores de senha e números de série."""
        html = re.sub(r"(?i)(type=['\"]?password['\"]?[^>]*value=['\"])[^'\"]*",
                      r"\1***", html)
        html = re.sub(r"(?i)(serial[^<>\n]{0,40}?[:=>'\"\s])([A-Z0-9]{8,})",
                      r"\1***", html)
        return html

from profiles import load_profiles


def _ask_ip(host0):
    """Pede o IP; vazio aceita o detectado. Repete enquanto for inválido."""
    while True:
        host = input(f"IP do modem [{host0}]: ").strip() or host0
        try:
            ipaddress.ip_address(host)
            return host
        except ValueError:
            print(f"IP inválido: {host!r}. Digite um IP válido "
                  f"ou deixe em branco para usar {host0}.")


def _unique_name(used, stem):
    """Evita sobrescrever: segundo arquivo com o mesmo nome ganha -2, -3..."""
    name = stem + ".html"
    n = 2
    while name in used:
        name = f"{stem}-{n}.html"
        n += 1
    used.add(name)
    return name


def main():
    profs = load_profiles()
    print("Procurando o modem...")
    try:
        found = detect(profs)
    except (ModemError, OSError) as e:
        print(f"Erro ao procurar o modem: {e}")
        return 1
    host0, prof = found if found else ("192.168.15.1", profs[0])
    print(f"Perfil: {prof.name}")
    host = _ask_ip(host0)
    user = input("Usuário [admin]: ").strip() or "admin"
    pwd = getpass.getpass("Senha (não aparece ao digitar): ")

    m = make_modem(host, prof)
    logged_in = False
    try:
        m.login(user, pwd)
        logged_in = True
        if getattr(m, "custom", False):
            print("Este modelo usa telas próprias; nada a exportar. Informações:")
            try:
                print(m.info())
            except Exception as e:  # noqa: BLE001
                print(f"Não foi possível ler as informações do modem: {e}")
                return 1
            return 0
        out = Path(__file__).parent / "paginas"
        try:
            out.mkdir(exist_ok=True)
        except OSError as e:
            print(f"Não foi possível criar a pasta {out}: {e}")
            return 1
        used = set()
        for name, page in m.pages.items():
            html = m.get(page)
            html = sanitize_html(html)
            fname = _unique_name(used, Path(page.split("?")[0]).stem)
            (out / fname).write_text(html, encoding="utf-8")
            print("salvo:", page)
        print(f"\nPronto. Veja a pasta: {out}")
        return 0
    except ModemError as e:
        print(f"Erro: {e}")
        return 1
    except OSError as e:
        print(f"Erro de rede ou de arquivo: {e}")
        return 1
    finally:
        if logged_in:
            try:
                m.logout()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    sys.exit(main())
