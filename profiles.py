"""Perfis de modems (operadora/modelo).

Para suportar um novo modem, crie um arquivo JSON na pasta 'perfis' com os
mesmos campos de Profile (veja perfis/exemplo.json.txt). Não é preciso mexer
no código.
"""
import ipaddress
import json
import os
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path

# login_kind permitidos (validado em load_profiles).
VALID_LOGIN_KINDS = {"auto", "form", "basic", "intelbras"}

# scheme permitidos (validado em load_profiles).
VALID_SCHEMES = {"http", "https", "auto"}

# Perfis JSON inválidos encontrados no último load_profiles():
# lista de (caminho_str, motivo_str). É limpa a cada chamada.
INVALID_PROFILES: list = []


@dataclass
class Profile:
    id: str
    name: str                      # nome exibido
    operator: str = ""
    model: str = ""
    host: str = "192.168.0.1"
    user: str = "admin"
    hint: str = ""                 # onde achar a senha (mostrado na ajuda)
    login_kind: str = "auto"       # auto | form | basic | intelbras
    driver: str = ""               # nome no registry (drivers/); "" = decide
                                   # pelo login_kind ("intelbras" -> driver
                                   # Intelbras, resto -> genérico HTML)
    scheme: str = "http"           # http | https | auto (auto: tenta https
                                   # e cai para http na primeira falha)
    start_page: str = ""           # página inicial ("" = raiz)
    login_url: str = ""            # só para login_kind=form
    user_field: str = ""
    pass_field: str = ""
    login_extra: dict = field(default_factory=dict)
    xor: int = 0                   # se != 0, usuário/senha são XOR com este valor
    logout_url: str = ""
    logged_out_marker: str = ""    # texto que só existe na tela de login
    signature: str = ""            # texto que identifica este modem na página inicial
    pages: dict = field(default_factory=dict)  # {"Nome": "pagina"}; vazio = descobrir
    verified: bool = False         # False = experimental (nunca testado em modem real)


VIVO_ASKEY = Profile(
    id="vivo-askey-rtf8225vw",
    name="Vivo Fibra - Askey RTF8225VW",
    operator="Vivo", model="Askey RTF8225VW",
    host="192.168.15.1", user="admin",
    hint="A senha de acesso costuma estar na etiqueta do modem, na caixa, na fatura "
         "ou no app Vivo. A etiqueta pode trazer só a senha do Wi-Fi.",
    login_kind="form", start_page="index_cliente.asp",
    login_url="cgi-bin/te_acceso_router.cgi",
    user_field="loginUsername", pass_field="loginPassword",
    login_extra={"curWebPage": "/index.asp"}, xor=0x1F,
    logout_url="cgi-bin/te_logout.cgi", logged_out_marker="txtUser",
    signature="te_acceso_router",
    verified=True,
    pages={
        "Status": "index_cliente.asp",
        "Internet": "settings-internet.asp",
        "Rede Local": "settings-local-network.asp",
        "Rede Wi-Fi": "settings-wireless-network-u.asp",
        "Jogos & Aplicativos": "settings-games.asp",
        "Firewall": "settings-firewall.asp",
        "Modo da WAN": "settings-wan-mode.asp",
        "Idioma": "device-management-language.asp",
        "Alterar Senha": "device-management-account-settings.asp",
        "Reiniciar": "device-management-resets.asp",
        "Estatística": "device-management-statistics.asp",
        "Histórico": "device-management-system-logs.asp",
        "Ferramentas": "device-management-utilities-internet.asp",
        "Sobre o Dispositivo": "about-power-box.asp",
    },
)

INTELBRAS_GF1200 = Profile(
    id="intelbras-gf1200",
    name="Intelbras GF1200 (e similares)",
    operator="Intelbras", model="GF1200",
    host="192.168.0.1", user="admin",
    hint="A senha de acesso está na etiqueta do aparelho. Não há senha "
         "padrão conhecida: se a etiqueta não trouxer a senha de acesso, "
         "use a senha que foi definida na primeira configuração.",
    login_kind="intelbras",
    driver="intelbras",
    signature="intelbras",
    verified=False,  # experimental até ser confirmado em modem real
)

HUAWEI_ECHOLIFE = Profile(
    id="huawei-echolife",
    name="Huawei EchoLife (HG8245, EG8145V5)",
    operator="Huawei", model="EchoLife HG8245 / EG8145V5",
    host="192.168.100.1", user="telecomadmin",
    hint="Usuário varia por modelo: root, telecomadmin ou Epuser. "
         "A senha está na etiqueta.",
    login_kind="auto", driver="huawei",
    signature="Huawei",
    verified=False,  # experimental até ser confirmado em modem real
)

ZTE_ZXHN = Profile(
    id="zte-zxhn",
    name="ZTE ZXHN (F660, F670, F680)",
    operator="ZTE", model="ZXHN F660 / F670 / F680",
    host="192.168.1.1", user="admin",
    hint="Senha admin, user ou a da etiqueta.",
    login_kind="auto", driver="zte",
    signature="ZTE",
    verified=False,  # experimental até ser confirmado em modem real
)

NOKIA_ONT = Profile(
    id="nokia-ont",
    name="Nokia ONT (G-140W, G-2426)",
    operator="Nokia", model="G-140W / G-2426",
    host="192.168.1.1", user="admin",
    hint="A senha de acesso está na etiqueta do aparelho.",
    login_kind="auto", driver="nokia",
    signature="Nokia",
    verified=False,  # experimental até ser confirmado em modem real
)

TPLINK_ARCHER = Profile(
    id="tplink-archer",
    name="TP-Link Archer (C6, C7, A7, AX10)",
    operator="TP-Link", model="Archer C6/C7/A7/AX10",
    host="192.168.0.1", user="admin",
    hint="A senha foi criada na primeira configuração; está na etiqueta "
         "só o Wi-Fi, não o acesso. O Archer novo (login criptografado) "
         "precisa da biblioteca tplinkrouterc6u (rode o Iniciar.bat) e "
         "só liga/desliga o Wi-Fi — trocar nome/senha é pelo navegador.",
    login_kind="auto", driver="tplink",
    signature="TP-LINK",
    verified=False,  # experimental até ser confirmado em modem real
)

DLINK_DIR = Profile(
    id="dlink-dir",
    name="D-Link DIR (615, 841, 842)",
    operator="D-Link", model="DIR-615/841/842",
    host="192.168.0.1", user="admin",
    hint="Senha em branco ou 'admin' (veja a etiqueta).",
    login_kind="auto", driver="dlink",
    signature="D-Link",
    verified=False,  # experimental até ser confirmado em modem real
)

TECHNICOLOR_CLARO = Profile(
    id="technicolor-claro",
    name="Technicolor / Sagemcom (Claro/NET)",
    operator="Claro/NET", model="TC7210/TG1692A/F@st 3890",
    host="192.168.0.1", user="admin",
    hint="A senha de acesso está na etiqueta do aparelho.",
    login_kind="auto", driver="technicolor",
    signature="Technicolor",
    verified=False,  # experimental até ser confirmado em modem real
)

# O ACtion vem ANTES do GF1200 na lista de propósito: a assinatura do
# GF1200 é "intelbras", que aparece na página do ACtion também, e a
# detecção casa perfis na ordem da lista. Com o ACtion primeiro, a
# assinatura "RG 1200" (que não existe na página do GF1200) casa antes
# do "intelbras" genérico. Sem isso, um ACtion seria detectado como
# GF1200 (API /api/v1) e o login falharia, pois o ACtion usa painel HTML.
INTELBRAS_ACTION = Profile(
    id="intelbras-action-rg1200",
    name="Intelbras ACtion (RG 1200, RF 1200)",
    operator="Intelbras", model="ACtion RG 1200 / RF 1200 / R1200",
    host="10.0.0.1", user="admin",
    hint="Senha admin nos modelos antigos; nos firmwares novos a senha "
         "é criada no primeiro acesso. Também abre em meuintelbras.local. "
         "Atenção: este é o roteador ACtion (painel HTML), diferente do "
         "GF1200 (API).",
    login_kind="auto", driver="intelbras-action",
    signature="RG 1200",
    verified=False,  # experimental até ser confirmado em modem real
)

MULTILASER_RE163 = Profile(
    id="multilaser-re163",
    name="Multilaser RE163 (RE160 e similares)",
    operator="Multilaser", model="RE163 / RE160",
    host="192.168.0.1", user="admin",
    hint="Usuário e senha padrão admin/admin; em alguns modelos a senha "
         "vem em branco. Veja a etiqueta.",
    login_kind="auto", driver="multilaser",
    signature="Multilaser",
    verified=False,  # experimental até ser confirmado em modem real
)

MERCUSYS_MW301R = Profile(
    id="mercusys-mw301r",
    name="Mercusys MW301R (MW305R, MW325R)",
    operator="Mercusys", model="MW301R / MW305R / MW325R",
    host="192.168.1.1", user="admin",
    hint="Sem senha de fábrica nos modelos atuais: a senha é criada no "
         "primeiro acesso (mwlogin.net ou 192.168.1.1). Modelos antigos "
         "usam admin/admin. O painel atual é dirigido por JavaScript e "
         "pode não funcionar com o login por formulário — nesse caso o "
         "programa avisa.",
    login_kind="auto", driver="mercusys",
    signature="Mercusys",
    verified=False,  # experimental até ser confirmado em modem real
)

GENERIC = Profile(
    id="generico", name="Outro modem / roteador (detecção automática)",
    host="192.168.0.1", user="admin",
    hint="Veja a etiqueta do aparelho ou o manual da operadora. Usuário comum: admin.",
    login_kind="auto",
)

def label(p):
    return p.name if p.verified else p.name + "  (experimental)"


# endereços usados pelos modems mais comuns (para a detecção automática)
COMMON_HOSTS = ["192.168.15.1", "10.0.0.1", "192.168.0.1", "192.168.1.1",
                "192.168.100.1", "192.168.10.1", "192.168.2.1"]


def app_dir():
    """Pasta do programa (ao lado do .exe quando empacotado). Guarda backups e perfis do usuário."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent


def _bundled_dir():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent))


def _fallback_data_dir():
    """Pasta de dados do usuário quando app_dir() não é gravável."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        if base:
            return Path(base) / "ConfiguradorModem"
    return Path.home() / ".config" / "ConfiguradorModem"


def _writable(path):
    """True se path existir (ou puder ser criado) e for gravável."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(path, os.W_OK)


def user_data_dir():
    """Pasta gravável para dados do usuário (config, perfis, backups)."""
    base = app_dir()
    if _writable(base):
        return base
    fallback = _fallback_data_dir()
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def backups_dir():
    """Pasta gravável para os backups.

    Tenta app_dir()/backups; se não for gravável (ex.: .exe instalado
    em Program Files), usa %APPDATA%/ConfiguradorModem/backups no
    Windows ou ~/.config/ConfiguradorModem/backups.
    """
    preferred = app_dir() / "backups"
    if _writable(preferred):
        return preferred
    fallback = _fallback_data_dir() / "backups"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


# Extensões de arquivos de página de modem: um valor sem "/" que
# termina com uma delas é nome de arquivo, não host (ex.:
# "index_cliente.asp"). Qualquer outro valor com ponto é tratado
# como domínio (ver _external_target).
_PAGE_EXTENSIONS = {"asp", "aspx", "html", "htm", "php", "cgi", "jsp",
                    "lp", "js", "css", "xml", "json", "txt", "ico", "png"}


def is_local_host(host):
    """True se `host` é um endereço da rede local.

    Aceita: IP privado, loopback ou link-local, ou "localhost" (com
    ou sem porta). Qualquer outra coisa — inclusive um domínio público
    como "mwlogin.net" ou "evil.com" — devolve False: sem resolver o
    DNS não dá para saber para onde um nome aponta, e um perfil
    malicioso poderia apontar um domínio para um servidor na internet.
    Domínios locais de aparelho (ex.: "meuintelbras.local") também não
    passam por esse motivo; use o IP do aparelho no perfil.
    """
    if not isinstance(host, str) or not host:
        return False
    host = host.strip().lower()
    if host in ("localhost", "localhost.localdomain"):
        return True
    # Tira a porta, se houver ("192.168.0.1:8080").
    if host.count(":") == 1:
        before, after = host.split(":")
        if after.isdigit():
            host = before
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def _external_target(values):
    """Primeiro valor que aponta para fora da rede local; senão ''.

    Vale para IP público (ex.: 8.8.8.8), URL absoluta para domínio
    (ex.: https://evil.com/login) e domínio sem esquema (ex.:
    "mwlogin.net"). Caminhos relativos ("cgi-bin/x.cgi") e nomes de
    arquivo de página ("index_cliente.asp") não são hosts e passam.
    """
    from urllib.parse import urlparse  # noqa: PLC0415
    for v in values:
        if not isinstance(v, str) or not v:
            continue
        if "://" in v:
            host = urlparse(v).hostname or ""
            if host and not is_local_host(host):
                return v
            continue
        if "/" in v or "\\" in v:
            continue  # caminho relativo, não host
        if is_local_host(v):
            continue
        # Valor sem esquema nem barra: host se tiver ponto e o sufixo
        # não for extensão de página (ex.: "mwlogin.net" é host,
        # "index_cliente.asp" é arquivo).
        if "." in v:
            suffix = v.rsplit(".", 1)[-1].lower()
            if suffix not in _PAGE_EXTENSIONS:
                return v
    return ""


def load_profiles(folder=None):
    INVALID_PROFILES.clear()
    folders = [Path(folder)] if folder else [_bundled_dir() / "perfis", app_dir() / "perfis"]
    # INTELBRAS_ACTION antes de INTELBRAS_GF1200 de propósito (ver o
    # comentário no perfil): a detecção casa assinaturas na ordem.
    found = [VIVO_ASKEY, INTELBRAS_ACTION, INTELBRAS_GF1200, HUAWEI_ECHOLIFE,
             ZTE_ZXHN, NOKIA_ONT, TPLINK_ARCHER, DLINK_DIR, TECHNICOLOR_CLARO,
             MULTILASER_RE163, MERCUSYS_MW301R]
    known = {f.name for f in fields(Profile)}
    seen = set()
    for folder in folders:
        if folder in seen or not folder.is_dir():
            continue
        seen.add(folder)
        for p in sorted(folder.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                INVALID_PROFILES.append((str(p), f"JSON inválido ou ilegível: {e}"))
                continue
            if not isinstance(data, dict):
                INVALID_PROFILES.append((str(p), "o JSON precisa ser um objeto com os campos do perfil"))
                continue
            if not data.get("id") or not data.get("name"):
                INVALID_PROFILES.append((str(p), "faltam os campos obrigatórios 'id' e/ou 'name'"))
                continue
            login_kind = data.get("login_kind", "auto")
            if login_kind not in VALID_LOGIN_KINDS:
                INVALID_PROFILES.append(
                    (str(p), f"login_kind inválido: {login_kind!r} "
                             f"(permitidos: {', '.join(sorted(VALID_LOGIN_KINDS))})"))
                continue
            scheme = data.get("scheme", "http")
            if scheme not in VALID_SCHEMES:
                INVALID_PROFILES.append(
                    (str(p), f"scheme inválido: {scheme!r} "
                             f"(permitidos: {', '.join(sorted(VALID_SCHEMES))})"))
                continue
            # O host é onde vão usuário e senha: só aceita endereço da
            # rede local (IP privado/loopback/link-local ou localhost).
            # Um domínio aqui (ex.: "mwlogin.net") seria recusado pelo
            # _external_target abaixo, mas a checagem direta dá o motivo
            # certo no erro.
            host = data.get("host", "")
            if host and not is_local_host(host):
                INVALID_PROFILES.append(
                    (str(p), f"host fora da rede local: {host!r} "
                             "(só IPs privados ou localhost são permitidos)"))
                continue
            urls = [data.get("host", ""), data.get("login_url", ""), data.get("logout_url", "")]
            urls += [v for v in (data.get("pages") or {}).values() if isinstance(v, str)]
            bad = _external_target(urls)
            if bad:
                INVALID_PROFILES.append(
                    (str(p), f"aponta para fora da rede local: {bad!r} "
                             "(só IPs privados são permitidos)"))
                continue
            driver = data.get("driver", "") or ""
            if driver:
                try:
                    from drivers import DRIVERS

                    known_drivers = set(DRIVERS)
                except ImportError:
                    known_drivers = {"generic", "intelbras"}
                if driver not in known_drivers:
                    INVALID_PROFILES.append(
                        (str(p), f"driver desconhecido: {driver!r} "
                                 f"(conhecidos: {', '.join(sorted(known_drivers))})"))
                    continue
            try:
                prof = Profile(**{k: v for k, v in data.items() if k in known})
            except TypeError as e:
                INVALID_PROFILES.append((str(p), f"campos inválidos: {e}"))
                continue
            prof.name = prof.name.replace(" [não testado]", "")
            found.append(prof)
    found.append(GENERIC)
    return found
