"""Driver para ONTs Nokia / Alcatel-Lucent (G-140W-C, G-2426G-A e
similares, usados por Claro fibra).

Driver fino: a interface web é HTML com login por formulário, então
herda tudo do Modem genérico (descoberta do formulário de login e das
páginas). Só ajusta o que é específico desta marca: as assinaturas
usadas na detecção automática.

Dados conhecidos (não inventados):
  IP: 192.168.1.1
  Usuário: admin
  Senha: na etiqueta do aparelho (geralmente "admin" ou a impressa)

Experimental: nunca testado num aparelho real.
"""
from modem import Modem


class NokiaModem(Modem):
    """ONT Nokia / Alcatel-Lucent, via interface HTML genérica."""

    SIGNATURES = ["Nokia", "G-140W", "G-2426", "Alcatel-Lucent"]

    # False: usa a interface genérica de formulários HTML, não telas
    # próprias como o Intelbras.
    custom = False


try:
    from drivers.registry import register
    register("nokia", NokiaModem)
except Exception:  # registry ainda não existe: o registro é opcional aqui
    pass
