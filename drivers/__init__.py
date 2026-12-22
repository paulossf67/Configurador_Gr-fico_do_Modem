"""Pacote de drivers do Configurador de Modem.

Registra os drivers que existem: "generic" (modem.Modem) e "intelbras"
(intelbras.IntelbrasModem). Drivers de marca (tplink, dlink, technicolor,
huawei, zte, nokia, ...) são opcionais: cada import é tentado dentro de
try/except ImportError, de forma que a base funciona mesmo sem eles, e
cada módulo de driver se registra sozinho com `register()` no fim do
arquivo dele (veja drivers/base.py). A descoberta abaixo é só um
reforço: se o módulo existir e trouxer subclasses de RouterDriver,
elas são registradas mesmo sem o `register()` explícito.

Cuidado com ciclo de importação: intelbras.py importa drivers.base,
então o import do Intelbras aqui está dentro de try/except ImportError.
Se ele falhar por estar sendo importado pela primeira vez (o módulo
intelbras ainda não terminou de carregar), o próprio intelbras.py se
registra no fim do arquivo dele — o registro final fica correto
nos dois caminhos.
"""
import importlib
import re

from .base import RouterDriver
from .registry import DRIVERS, fingerprint, get_driver, register

__all__ = ["DRIVERS", "RouterDriver", "fingerprint", "get_driver", "register"]

# Driver genérico (HTML): sempre existe.
from modem import Modem

register("generic", Modem)

# Driver Intelbras (API /api/v1): existe no projeto; se o import falhar
# por ciclo (intelbras sendo carregado agora), ele se registra sozinho
# no fim de intelbras.py.
try:
    from intelbras import IntelbrasModem

    register("intelbras", IntelbrasModem)
except ImportError:
    pass


def _discover_brand_drivers():
    """Tenta importar os módulos de drivers de marca e registrar o que achar.

    Cada módulo é opcional: ImportError significa só que aquele driver
    ainda não existe, e a base segue funcionando sem ele.
    """
    for module_name in ("tplink", "tplink_new", "dlink", "technicolor", "huawei", "zte", "nokia",
                        "multilaser", "mercusys", "intelbras_action"):
        try:
            module = importlib.import_module(f".{module_name}", __package__)
        except ImportError:
            continue
        for obj in vars(module).values():
            # Aceita subclasses de RouterDriver e de Modem: alguns drivers
            # de marca herdam direto de Modem (também é um driver válido,
            # pois RouterDriver só acrescenta documentação a Modem).
            if (isinstance(obj, type) and issubclass(obj, Modem)
                    and obj not in (RouterDriver, Modem)
                    and obj.__name__ != "IntelbrasModem"):
                name = getattr(obj, "DRIVER_NAME", None)
                if not name:
                    name = re.sub(r"(Modem|Router|Driver)$", "", obj.__name__).lower()
                if name and name not in DRIVERS:
                    register(name, obj)


_discover_brand_drivers()
