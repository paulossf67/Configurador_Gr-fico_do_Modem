"""Driver para ONTs ZTE ZXHN (F660, F670/F670L, F680, H3600 e similares,
usados por Vivo e Claro fibra).

Driver fino: a interface web é HTML com login por formulário, então
herda tudo do Modem genérico (descoberta do formulário de login e das
páginas). Só ajusta o que é específico desta marca: as assinaturas
usadas na detecção automática. O Wi-Fi fica em Network > WLAN >
Security, mas as páginas são descobertas automaticamente.

Dados conhecidos (não inventados):
  IP: 192.168.1.1
  Usuário: admin (ou user)
  Senha: admin, user, ou a da etiqueta do aparelho

Experimental: nunca testado num aparelho real.
"""
from modem import Modem


class ZteModem(Modem):
    """ONT ZTE ZXHN, via interface HTML genérica."""

    SIGNATURES = ["ZTE", "ZXHN", "F660", "F670"]

    # False: usa a interface genérica de formulários HTML, não telas
    # próprias como o Intelbras.
    custom = False


try:
    from drivers.registry import register
    register("zte", ZteModem)
except Exception:  # registry ainda não existe: o registro é opcional aqui
    pass
