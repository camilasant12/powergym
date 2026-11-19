# app/services/comandos.py
import re
import unicodedata
from enum import Enum
from datetime import date, timedelta
from app.services import fechas
from app.services.consultas import texto_activas, texto_deudores, texto_vencimientos
from app.services.reportes import generar_reporte_dia, texto_cierre, texto_pagos_dia
from app.services.gym import (
    get_cierre_diario, listar_clientes_con_deudas, obtener_membresias_por_vencer, pagos_pendientes_aclaracion,
)
from app.services.aclaraciones import formatear_resumen_diario, get_aclaraciones_pendientes_del_dia

class ComandoConocido(str, Enum):
    CIERRE = "cierre"
    DEUDORES = "deudores"
    PENDIENTES = "pendientes"
    VENCIMIENTOS = "vencimientos"
    REPORTE = "reporte"
    ACTIVAS = "activas"
    PAGOS = "pagos"


COMANDOS_MAP: dict[str, ComandoConocido] = {
    "cierre": ComandoConocido.CIERRE,
    "cierre de caja": ComandoConocido.CIERRE,
    "caja": ComandoConocido.CIERRE,
    "cierre de hoy": ComandoConocido.CIERRE,
    "cierre del dia": ComandoConocido.CIERRE,
    "cierre de caja de hoy": ComandoConocido.CIERRE,
    "caja de hoy": ComandoConocido.CIERRE,
    "pagos": ComandoConocido.PAGOS,
    "quien pago": ComandoConocido.PAGOS,
    "quienes pagaron": ComandoConocido.PAGOS,
    "membresias activas": ComandoConocido.ACTIVAS,
    "listado de membresias activas": ComandoConocido.ACTIVAS,
    "lista de membresias activas": ComandoConocido.ACTIVAS,
    "todas las membresias activas": ComandoConocido.ACTIVAS,
    "todas las activas": ComandoConocido.ACTIVAS,
    "activas": ComandoConocido.ACTIVAS,
    "clientes activos": ComandoConocido.ACTIVAS,
    "deudores": ComandoConocido.DEUDORES,
    "quien debe": ComandoConocido.DEUDORES,
    "quién debe": ComandoConocido.DEUDORES,
    "pendientes": ComandoConocido.PENDIENTES,
    "dudas": ComandoConocido.PENDIENTES,
    "reporte": ComandoConocido.REPORTE,
    "reporte del dia": ComandoConocido.REPORTE,
    "reporte del día": ComandoConocido.REPORTE,
    "resumen del dia": ComandoConocido.REPORTE,
    "resumen del día": ComandoConocido.REPORTE,
    "vencimientos": ComandoConocido.VENCIMIENTOS,
    "a quien se le vence": ComandoConocido.VENCIMIENTOS,
    "a quién se le vence": ComandoConocido.VENCIMIENTOS,
}


def _normalizar(texto: str) -> str:
    """Minúsculas, sin tildes, sin signos (¿?¡!.,) y con los espacios en uno solo."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")
    solo_letras = re.sub(r"[^\w\s]", " ", sin_tildes.lower())
    return " ".join(solo_letras.split())


# las claves también se normalizan: "quién debe" y "quien debe" son la misma
_COMANDOS_NORMALIZADOS = {_normalizar(k): v for k, v in COMANDOS_MAP.items()}


_FECHA = r"(hoy|ayer|antier|anteayer|\d{1,2}(?: \d{1,2})?(?: \d{2,4})?)"
_CIERRE_FECHA = re.compile(rf"^cierre(?: de caja)?(?: de| del)? {_FECHA}$")
_PAGOS_FECHA = re.compile(
    rf"^(?:(?:todos )?(?:los )?pagos|quien(?:es)? pago|quien(?:es)? pagaron|reporte|resumen)(?: de| del| el)? {_FECHA}$")
_VENCEN_DIAS = re.compile(
    r"^(?:vencimientos|vencen|a quien se le vence|membresias por vencer)(?: en| de| los)?(?: proximos)? (\d{1,3}) dias?$")


def _a_fecha(pedido: str) -> date | None:
    """'hoy', 'ayer', 'antier', '11', '11 11' o '11 11 2025' (día mes año) -> fecha. None si no es una fecha."""
    hoy = fechas.hoy()
    if pedido == "hoy":
        return hoy
    if pedido == "ayer":
        return hoy - timedelta(days=1)
    if pedido in ("antier", "anteayer"):
        return hoy - timedelta(days=2)
    partes = [int(x) for x in pedido.split()]
    try:
        if len(partes) == 1:                      # solo el día: de este mes (o del anterior si aún no llega)
            f = date(hoy.year, hoy.month, partes[0])
            return f if f <= hoy else (hoy.replace(day=1) - timedelta(days=1)).replace(day=partes[0])
        anio = hoy.year if len(partes) == 2 else partes[2] + (2000 if partes[2] < 100 else 0)
        return date(anio, partes[1], partes[0])   # día/mes, como se escribe en Colombia
    except ValueError:
        return None


def _fecha_pedida(texto: str) -> date | None:
    """'cierre de ayer' / 'cierre del 10/11' / 'pagos de ayer' / 'pagos del 11' -> la fecha. None si no hay."""
    normal = _normalizar(texto)
    m = _CIERRE_FECHA.match(normal) or _PAGOS_FECHA.match(normal)
    return _a_fecha(m.group(1)) if m else None


def _dias_pedidos(texto: str) -> int:
    m = _VENCEN_DIAS.match(_normalizar(texto))
    return max(1, min(int(m.group(1)), 90)) if m else 3


def detectar_comando(texto: str) -> ComandoConocido | None:
    """
    Detecta si el mensaje es un comando de consulta conocido: el mensaje ENTERO tiene que ser
    el comando (ignora mayúsculas, tildes, signos y espacios de más: "¡Cierre!" vale).
    También: "cierre de ayer", "cierre del 10/11", "vencen en 7 días". Si no, None y sigue al agente.
    """
    normal = _normalizar(texto)
    if normal in _COMANDOS_NORMALIZADOS:
        return _COMANDOS_NORMALIZADOS[normal]
    if _CIERRE_FECHA.match(normal) and _fecha_pedida(texto):
        return ComandoConocido.CIERRE
    if _PAGOS_FECHA.match(normal) and _fecha_pedida(texto):
        return ComandoConocido.REPORTE if normal.startswith(("reporte", "resumen")) else ComandoConocido.PAGOS
    if _VENCEN_DIAS.match(normal):
        return ComandoConocido.VENCIMIENTOS
    return None


# app/services/comandos.py (agregar al final, junto a detectar_comando)
def ejecutar_comando(db, comando: ComandoConocido, texto: str = "") -> str:
    if comando == ComandoConocido.CIERRE:
        return texto_cierre(get_cierre_diario(db=db, fecha=_fecha_pedida(texto)))

    elif comando == ComandoConocido.DEUDORES:
        return texto_deudores(listar_clientes_con_deudas(db=db))

    elif comando == ComandoConocido.PENDIENTES:
        texto = formatear_resumen_diario(get_aclaraciones_pendientes_del_dia(db))
        pagos_sin_cuadrar = pagos_pendientes_aclaracion(db)
        if pagos_sin_cuadrar:
            texto += (f"\nAdemás hay {len(pagos_sin_cuadrar)} pagos cuyo monto no cuadra con "
                      "sus líneas: revísalos en el dashboard.")
        return texto

    elif comando == ComandoConocido.REPORTE:
        return generar_reporte_dia(db, _fecha_pedida(texto))

    elif comando == ComandoConocido.PAGOS:
        return texto_pagos_dia(db, _fecha_pedida(texto))

    elif comando == ComandoConocido.VENCIMIENTOS:
        dias = _dias_pedidos(texto)
        return texto_vencimientos(obtener_membresias_por_vencer(db=db, days=dias), dias)

    elif comando == ComandoConocido.ACTIVAS:
        # activa = la última membresía del cliente vence hoy o después (mismo criterio que "por vencer")
        return texto_activas(obtener_membresias_por_vencer(db=db, days=800))

    return "Comando no reconocido."