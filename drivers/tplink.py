"""Driver para roteadores TP-Link Archer (C6, C7, A7, AX10 e similares).

Dois modelos de interface, um só perfil:

- ANTIGO, com interface HTML e login por formulário ou HTTP Basic, e
  páginas em /userRpm/ (ex.: o Wi-Fi em WlanSecurityRpm.htm). Usa o
  login genérico de Modem (descobre o formulário e as páginas).
- NOVO, com interface em JavaScript e login criptografado (AES+RSA,
  POST /cgi/login). O login() abaixo detecta essa interface e delega
  para drivers/tplink_new.py (TplinkNewModem), que usa a biblioteca
  tplinkrouterc6u. Sem a biblioteca instalada, avisa como instalar.

Dados do aparelho (não inventados): IP 192.168.0.1 (alguns 192.168.1.1),
usuário admin, senha criada na primeira configuração (não há senha
padrão — a etiqueta só traz o Wi-Fi, não o acesso).
"""
import logging

try:
    # Quando a base de drivers existir, herda dela; sem ela, de Modem.
    from drivers.base import RouterDriver as _Base
except Exception:  # noqa: BLE001
    from modem import Modem as _Base

from modem import ModemError, parse_forms

logger = logging.getLogger(__name__)


class TplinkModem(_Base):
    """TP-Link Archer antigo (HTML). Interface genérica, não telas próprias."""

    SIGNATURES = ["TP-LINK", "tplinkwifi", "Archer", "tplink"]
    custom = False

    def login(self, user, password):
        # Detecta a interface nova criptografada antes de tentar o login
        # genérico: página inicial menciona /cgi/login ou tplinkwifi e
        # não traz nenhum formulário de login em HTML.
        try:
            home = self.get(self.profile.start_page or "")
        except ModemError:
            # Sem página inicial legível (ex.: pede Basic Auth na raiz):
            # deixa o login genérico decidir.
            return super().login(user, password)
        low = home.lower()
        has_login_form = any(
            f.kind == "password" for form in parse_forms(home) for f in form.fields
        )
        if ("cgi/login" in low or "tplinkwifi" in low) and not has_login_form:
            # Interface nova: delega ao driver da API criptografada.
            # O app guarda a instância criada por make_modem, então o
            # login transforma ESTA instância no driver novo (mesma
            # classe-base, só muda o comportamento da sessão).
            logger.info("TP-Link %s usa a interface nova; delegando ao driver novo.", self.host)
            from drivers.tplink_new import TplinkNewModem

            new = TplinkNewModem(self.host, self.profile, timeout=self.timeout)
            new.login(user, password)  # levanta ModemError claro se faltar a lib
            self.__dict__.update(new.__dict__)
            self.__class__ = TplinkNewModem
            return True
        return super().login(user, password)


try:
    from drivers.registry import register
    register("tplink", TplinkModem)
except Exception:  # noqa: BLE001
    pass
