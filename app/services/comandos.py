# app/services/comandos.py
from enum import Enum
from app.services.reportes import get_cierre_diario
from app.services.deudas import listar_clientes_con_deudas
from app.services.pagos import get_pagos_pendientes_aclaracion
from app.services.membresias import obtener_membresias_por_vencer

class ComandoConocido(str, Enum):
    CIERRE = "cierre"
    DEUDORES = "deudores"
    PENDIENTES = "pendientes"
    VENCIMIENTOS = "vencimientos"


COMANDOS_MAP: dict[str, ComandoConocido] = {
    "cierre": ComandoConocido.CIERRE,
    "cierre de caja": ComandoConocido.CIERRE,
    "caja": ComandoConocido.CIERRE,
    "deudores": ComandoConocido.DEUDORES,
    "quien debe": ComandoConocido.DEUDORES,
    "quién debe": ComandoConocido.DEUDORES,
    "pendientes": ComandoConocido.PENDIENTES,
    "vencimientos": ComandoConocido.VENCIMIENTOS,
    "a quien se le vence": ComandoConocido.VENCIMIENTOS,
    "a quién se le vence": ComandoConocido.VENCIMIENTOS,
}


def detectar_comando(texto: str) -> ComandoConocido | None:
    """
    Detecta si el mensaje es un comando de consulta conocido (match exacto,
    normalizado). Si no matchea exactamente, devuelve None -- el mensaje
    pasa al siguiente paso del pipeline (LLM, cuando exista).
    """
    texto_normalizado = texto.strip().lower()
    return COMANDOS_MAP.get(texto_normalizado)


# app/services/comandos.py (agregar al final, junto a detectar_comando)
def ejecutar_comando(db, comando: ComandoConocido) -> str:
    if comando == ComandoConocido.CIERRE:
        resultado = get_cierre_diario(db=db)
        return f"Cierre de hoy: ${resultado['total_general']}"

    elif comando == ComandoConocido.DEUDORES:
        deudores = listar_clientes_con_deudas(db=db)
        if not deudores:
            return "No hay deudores pendientes 🎉"
        return "\n".join(f"- {d['cliente_nombre']}: ${d['total_debe']}" for d in deudores)

    elif comando == ComandoConocido.PENDIENTES:
        pendientes = get_pagos_pendientes_aclaracion(db=db)
        if not pendientes:
            return "No hay pagos pendientes de aclarar."
        return f"Hay {len(pendientes)} pagos pendientes de aclarar."

    elif comando == ComandoConocido.VENCIMIENTOS:
        vencimientos = obtener_membresias_por_vencer(db=db, days=3)
        if not vencimientos:
            return "No hay vencimientos próximos."
        return "\n".join(f"- {m['cliente_nombre']}: {m['fecha_fin']}" for m in vencimientos)

    return "Comando no reconocido."