# app/services/consultas.py
"""
Texto de TODAS las respuestas a consultas (deudores, vencimientos, membresía de alguien, pagos de
alguien...). Lo escribe el programa con plantillas fijas: así las cifras salen tal cual de la base
y la respuesta tiene siempre la misma forma, la pida un comando o el modelo.
"""
from datetime import date, datetime
from decimal import Decimal

from app.services import fechas
from app.services.formato import pesos

MAX_LINEAS = 15   # una lista más larga se corta con "… y N más" (WhatsApp no es un reporte)


def _fecha(valor) -> date | None:
    if valor is None or isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    if isinstance(valor, datetime):
        return valor.date()
    return date.fromisoformat(str(valor)[:10])


def _dmy(valor) -> str:
    return _fecha(valor).strftime("%d/%m/%Y")


def _dias(n: int) -> str:
    return f"{n} día" + ("" if n == 1 else "s")


def _numeradas(lineas: list[str]) -> list[str]:
    salida = [f"{i}. {t}" for i, t in enumerate(lineas[:MAX_LINEAS], 1)]
    if len(lineas) > MAX_LINEAS:
        salida.append(f"… y {len(lineas) - MAX_LINEAS} más")
    return salida


def texto_deudores(deudores: list[dict]) -> str:
    if not deudores:
        return "📒 No hay deudores pendientes 🎉"
    total = sum(Decimal(str(d["total_debe"])) for d in deudores)
    lineas = [f"{d['cliente_nombre']} · {pesos(d['total_debe'])}" for d in deudores]
    return "\n".join([f"📒 Deudores ({len(deudores)}) · total {pesos(total)}"] + _numeradas(lineas))


def _cuando_vence(dias: int, fecha_fin) -> str:
    if dias <= 0:
        return "hoy"
    if dias == 1:
        return f"mañana ({_fecha(fecha_fin).strftime('%d/%m')})"
    return f"en {dias} días ({_fecha(fecha_fin).strftime('%d/%m')})"


def _faltan(dias: int) -> str:
    return "hoy" if dias <= 0 else "mañana" if dias == 1 else f"faltan {dias} días"


def texto_vencimientos(membresias: list[dict], dias: int = 3) -> str:
    alcance = "hoy" if dias == 1 else f"en los próximos {dias} días"
    if not membresias:
        return f"⏳ No hay membresías que venzan {alcance}."
    lineas = [f"{m['cliente_nombre']} · {_cuando_vence(int(m['dias_restantes']), m['fecha_fin'])}"
              for m in membresias]
    return "\n".join([f"⏳ Vencen {alcance} ({len(membresias)})"] + _numeradas(lineas))


def texto_activas(activas: list[dict]) -> str:
    if not activas:
        return "✅ No hay membresías activas."
    lineas = [f"{m['cliente_nombre']} · vence {_dmy(m['fecha_fin'])}" for m in activas]
    return "\n".join([f"✅ Membresías activas ({len(activas)})"] + [
        f"{i}. {t}" for i, t in enumerate(lineas, 1)])   # esta lista sí va entera: es el listado completo


def texto_membresia(nombre: str, estado: dict) -> str:
    e = estado.get("estado")
    if e == "SIN_MEMBRESIA" or not estado.get("fecha_fin"):
        detalle = "sin membresía registrada"
    else:
        plan = str(estado.get("tipo_membresia") or "Membresía").capitalize()
        dias = int(estado.get("dias_restantes") or 0)
        if e == "ACTIVA":
            detalle = f"{plan} · ACTIVA · vence {_dmy(estado['fecha_fin'])} ({_faltan(dias)})"
        else:
            detalle = f"{plan} · VENCIDA · venció {_dmy(estado['fecha_fin'])} (hace {_dias(abs(dias))})"
    return f"👤 {nombre}\nMembresía: {detalle}"


def texto_deuda_cliente(nombre: str, saldo) -> str:
    saldo = Decimal(str(saldo))
    return f"👤 {nombre}\n" + (f"Debe: {pesos(saldo)}" if saldo > 0 else "No debe nada ✅")


def texto_pagos_cliente(nombre: str, pagos: list[dict], fecha=None) -> str:
    f = _fecha(fecha)
    if f is None:
        cuando = "pagos registrados"
    elif f == fechas.hoy():
        cuando = "pagos de hoy"
    else:
        cuando = f"pagos del {_dmy(f)}"
    if not pagos:
        return f"👤 {nombre} · {cuando}\nSin pagos registrados."
    lineas = []
    for p in pagos:
        concepto = " + ".join(str(l.get("concepto") or l.get("tipo")).capitalize() for l in p.get("lineas") or []) or "Pago"
        lineas.append(f"P{p['pago_id']} · {_fecha(p['fecha']).strftime('%d/%m')} · {concepto} "
                      f"{pesos(p['monto_total'])} · {str(p['metodo_pago']).capitalize()}")
    return "\n".join([f"👤 {nombre} · {cuando} ({len(pagos)})"] + lineas[:MAX_LINEAS]
                     + ([f"… y {len(pagos) - MAX_LINEAS} más"] if len(pagos) > MAX_LINEAS else []))


def texto_de_lecturas(lecturas: list[dict], nombres: dict[int, str]) -> str | None:
    """
    Respuesta del programa a una consulta que el modelo resolvió con herramientas de lectura.
    `lecturas`: [{"tool", "args", "resultado"}] en el orden en que se hicieron.
    None si no hay nada que el programa sepa redactar (el modelo escribe la respuesta, como antes)
    o si falta algo para hacerlo bien (p. ej. el nombre de un cliente).
    """
    from app.services.reportes import texto_cierre
    bloques, vistos = [], set()
    for l in lecturas:
        tool, args, res = l["tool"], l["args"], l["resultado"]
        clave = (tool, str(sorted(args.items())))
        if clave in vistos:
            continue
        vistos.add(clave)
        if tool == "listar_clientes_con_deudas":
            bloques.append(texto_deudores(res["deudores"]))
        elif tool == "obtener_membresias_por_vencer":
            bloques.append(texto_vencimientos(res["membresias"], int(args.get("days", 3))))
        elif tool == "get_pagos_del_dia":
            bloques.append(res["texto"])
        elif tool == "get_cierre_diario":
            bloques.append(texto_cierre(res))
        elif tool in ("get_membresia_estado", "get_customer_balance", "get_pagos_cliente"):
            nombre = nombres.get(args.get("cliente_id"))
            if not nombre:
                return None
            if tool == "get_membresia_estado":
                bloques.append(texto_membresia(nombre, res))
            elif tool == "get_customer_balance":
                bloques.append(texto_deuda_cliente(nombre, res["saldo"]))
            else:
                bloques.append(texto_pagos_cliente(nombre, res["pagos"], args.get("fecha")))
    return "\n\n".join(bloques) if bloques else None
