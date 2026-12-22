"""Driver para roteadores Mercusys MW301R (MW305R, MW325R e similares).

A Mercusys é da TP-Link e o painel é o mwlogin.net (IP 192.168.1.1).
Nos modelos atuais NÃO há senha de fábrica: a senha de acesso é
criada no primeiro acesso, e nem há campo de usuário (só senha).
Em firmwares antigos o login é admin/admin.

Este driver é fino (interface genérica, custom=False): herda o login
de Modem, que descobre o formulário da página inicial.

Dúvida que ficou: o painel atual da linha MW é dirigido por
JavaScript (como o do TP-Link novo), então o login genérico por
formulário HTML pode não funcionar nos firmwares atuais — nesse caso
o programa avisa que não achou a tela de login. Nos firmwares
antigos (admin/admin, com formulário) o caminho genérico funciona.
Por isso o perfil nasce experimental e o hint explica os dois casos.
"""
import logging

try:
    # Quando a base de drivers existir, herda dela; sem ela, de Modem.
    from drivers.base import RouterDriver as _Base
except Exception:  # noqa: BLE001
    from modem import Modem as _Base

logger = logging.getLogger(__name__)


class MercusysModem(_Base):
    """Mercusys MW301R (HTML). Interface genérica, não telas próprias."""

    SIGNATURES = ["Mercusys", "MERCUSYS", "MW301R", "MW305R", "MW325R", "mwlogin"]
    custom = False


try:
    from drivers.registry import register
    register("mercusys", MercusysModem)
except Exception:  # noqa: BLE001
    pass
