from datetime import date
from decimal import Decimal
from sqlalchemy import func as sqlfunc
from sqlalchemy.orm import Session
from app.models.models import (
    Aclaracion, Cliente, Deuda, EstadoAclaracion, EstadoDeuda, EstadoPago, Evento, MensajeRaw, Pago,
)
from app.services import fechas
from app.services.aclaraciones import get_aclaraciones_pendientes_del_dia
from app.services.formato import pesos
from app.services.membresias import obtener_membresias_por_vencer
from app.services import gym

def get_cierre_diario(db: Session, fecha: date | None = None) -> dict:
    """
    Cierre de caja de un día específico (hoy por defecto).
    Desglosa por método de pago Y por categoría (membresía vs producto),
    porque un solo pago puede tener líneas de ambas categorías.
    """
    if fecha is None:
        fecha = fechas.hoy()

    # el día en hora de Colombia: un pago de las 8 p.m. es de ese día aunque
    # en UTC ya sea el siguiente
    inicio_dia, inicio_dia_siguiente = fechas.limites_del_dia(fecha)

    pagos_del_dia = (
        db.query(Pago)
        .filter(
            Pago.timestamp >= inicio_dia,
            Pago.timestamp < inicio_dia_siguiente,
            Pago.estado == EstadoPago.CONFIRMADO,  # los pendientes de aclaración no cuentan aún
        )
        .all()
    )

    por_metodo: dict[str, Decimal] = {}
    por_categoria: dict[str, Decimal] = {}
    total_general = Decimal("0")

    for pago in pagos_del_dia:
        metodo = pago.metodo_pago.value
        por_metodo[metodo] = por_metodo.get(metodo, Decimal("0")) + pago.monto_total
        total_general += pago.monto_total

        for linea in pago.lineas:
            categoria = linea.tipo.value
            por_categoria[categoria] = por_categoria.get(categoria, Decimal("0")) + linea.monto

    pendientes_aclaracion = (
        db.query(Pago)
        .filter(
            Pago.timestamp >= inicio_dia,
            Pago.timestamp < inicio_dia_siguiente,
            Pago.estado == EstadoPago.PENDIENTE_ACLARACION,
        )
        .count()
    )

    return {
        "fecha": fecha,
        "total_general": total_general,
        "por_metodo_pago": por_metodo,
        "por_categoria": por_categoria,
        "cantidad_pagos": len(pagos_del_dia),
        "pendientes_de_aclaracion": pendientes_aclaracion,
    }


def _concepto_de(pago: Pago) -> str:
    nombres = [
        (l.tipo_membresia.nombre.value.capitalize() if l.tipo_membresia
         else l.producto_servicio.nombre if l.producto_servicio else l.tipo.value.capitalize())
        for l in pago.lineas
    ]
    return " + ".join(nombres) or "Pago"


def datos_reporte_dia(db: Session, fecha: date | None = None) -> dict:
    """
    La misma información del reporte de fin de día, como datos para la pantalla Hoy del dashboard.
    """
    fecha = fecha or fechas.hoy()
    inicio, fin = fechas.limites_del_dia(fecha)
    zona = fechas.ZONA_HORARIA

    pagos = (
        db.query(Pago)
        .filter(Pago.timestamp >= inicio, Pago.timestamp < fin, Pago.estado != EstadoPago.ANULADO)
        .order_by(Pago.timestamp.asc())
        .all()
    )
    ids_clientes = {p.cliente_id for p in pagos if p.cliente_id}
    nombres = {c.id: c.nombre for c in db.query(Cliente).filter(Cliente.id.in_(ids_clientes))} if ids_clientes else {}
    cierre = get_cierre_diario(db, fecha)

    anulaciones = (
        db.query(Evento)
        .filter(Evento.tipo == "PAGO_ANULADO", Evento.timestamp >= inicio, Evento.timestamp < fin)
        .order_by(Evento.timestamp.asc())
        .all()
    )
    deudas = (
        db.query(Deuda)
        .filter(Deuda.fecha >= inicio, Deuda.fecha < fin, Deuda.estado != EstadoDeuda.ANULADA)
        .order_by(Deuda.fecha.asc())
        .all()
    )
    resueltas = (
        db.query(Aclaracion)
        .filter(Aclaracion.estado == EstadoAclaracion.RESUELTA,
                Aclaracion.resuelto_timestamp >= inicio, Aclaracion.resuelto_timestamp < fin)
        .order_by(Aclaracion.id.asc())
        .all()
    )
    return {
        "fecha": fecha,
        "total": cierre["total_general"],
        "por_metodo": cierre["por_metodo_pago"],
        "pagos": [
            {
                "id": p.id,
                "hora": p.timestamp.astimezone(zona).strftime("%H:%M"),
                "cliente": nombres.get(p.cliente_id, "Sin cliente"),
                "concepto": _concepto_de(p),
                "monto": p.monto_total,
                "metodo": p.metodo_pago.value.capitalize(),
                "reportado_por": p.reportado_por,
                "por_aclarar": p.estado == EstadoPago.PENDIENTE_ACLARACION,
            }
            for p in pagos
        ],
        "anulados": [
            {
                "pago_id": e.ref_pago_id,
                "cliente": (e.datos or {}).get("cliente") or "Sin cliente",
                "monto": (e.datos or {}).get("monto"),
                "anulado_por": e.reportado_por,
                "hora": e.timestamp.astimezone(zona).strftime("%H:%M"),
            }
            for e in anulaciones
        ],
        "deudas": [
            {"cliente": d.cliente.nombre, "monto": d.monto, "concepto": d.concepto, "pago_id": d.pago_id}
            for d in deudas
        ],
        "dudas": get_aclaraciones_pendientes_del_dia(db),
        "dudas_resueltas": resueltas,
        "por_vencer": obtener_membresias_por_vencer(db),
    }


def datos_dia_local(db: Session, fecha: date) -> dict:
    """Pagos, anulados y deudas del día en la base local, con la forma común (ver gym.datos_dia)."""
    inicio, fin = fechas.limites_del_dia(fecha)
    zona = fechas.ZONA_HORARIA
    pagos = (
        db.query(Pago)
        .filter(Pago.timestamp >= inicio, Pago.timestamp < fin, Pago.estado != EstadoPago.ANULADO)
        .order_by(Pago.timestamp.asc())
        .all()
    )
    ids_clientes = {p.cliente_id for p in pagos if p.cliente_id}
    nombres = {c.id: c.nombre for c in db.query(Cliente).filter(Cliente.id.in_(ids_clientes))} if ids_clientes else {}
    anulaciones = (
        db.query(Evento)
        .filter(Evento.tipo == "PAGO_ANULADO", Evento.timestamp >= inicio, Evento.timestamp < fin)
        .order_by(Evento.timestamp.asc())
        .all()
    )
    deudas = (
        db.query(Deuda)
        .filter(Deuda.fecha >= inicio, Deuda.fecha < fin, Deuda.estado != EstadoDeuda.ANULADA)
        .order_by(Deuda.fecha.asc())
        .all()
    )
    return {
        "cierre": get_cierre_diario(db, fecha),
        "pagos": [{
            "numero": p.id,
            "hora": p.timestamp.astimezone(zona).strftime("%H:%M"),
            "cliente": nombres.get(p.cliente_id, "Sin cliente"),
            "concepto": _concepto_de(p),
            "monto": p.monto_total,
            "metodo": p.metodo_pago.value.capitalize(),
            "reportado_por": p.reportado_por,
            "por_aclarar": p.estado == EstadoPago.PENDIENTE_ACLARACION,
        } for p in pagos],
        "anulados": [{
            "numero": e.ref_pago_id,
            "cliente": (e.datos or {}).get("cliente"),
            "monto": (e.datos or {}).get("monto"),
            "anulado_por": e.reportado_por,
        } for e in anulaciones],
        "deudas": [{"cliente": d.cliente.nombre, "monto": d.monto, "concepto": d.concepto} for d in deudas],
    }


_NOMBRE_CATEGORIA = {
    "GYM": "Membresías", "MEMBERSHIP_PAYMENT": "Membresías",
    "PRODUCTO": "Productos", "PRODUCT_SALE": "Productos",
}


def texto_cierre(cierre: dict) -> str:
    """
    El cierre de caja redactado POR EL PROGRAMA (no por el modelo): siempre sale con la misma forma
    y las cifras vienen tal cual de la base. "Movimientos" = pagos de membresía + ventas de productos.
    """
    fecha = cierre.get("fecha") or fechas.hoy()
    titulo = f"💰 Cierre de caja — {fecha.strftime('%d/%m/%Y')}"
    movimientos = int(cierre.get("cantidad_pagos") or 0)
    if movimientos == 0:
        return f"{titulo}\nHoy no se ha registrado ningún pago."
    lineas = [titulo, f"Total: {pesos(cierre['total_general'])} · {movimientos} movimientos"]
    if cierre.get("por_metodo_pago"):
        lineas.append("Por método: " + " · ".join(
            f"{m.capitalize()} {pesos(v)}" for m, v in cierre["por_metodo_pago"].items()))
    categorias = {}
    for clave, v in (cierre.get("por_categoria") or {}).items():
        nombre = _NOMBRE_CATEGORIA.get(str(clave).upper(), str(clave).capitalize())
        categorias[nombre] = categorias.get(nombre, 0) + v
    if categorias:
        lineas.append("Por categoría: " + " · ".join(f"{n} {pesos(v)}" for n, v in categorias.items()))
    por_aclarar = int(cierre.get("pendientes_de_aclaracion") or 0)
    if por_aclarar:
        lineas.append(f"⚠️ {por_aclarar} pagos por aclarar no están en este total.")
    return "\n".join(lineas)


def _lineas_pagos(datos: dict, vacio: str) -> list[str]:
    """Los pagos del día con su número (P45), uno por línea, y el total por método."""
    pagos, cierre = datos["pagos"], datos["cierre"]
    if not pagos:
        return [f"💰 {vacio}"]
    lineas = [f"💰 Pagos ({len(pagos)}) · total {pesos(cierre['total_general'])}"]
    for p in pagos:
        por_aclarar = " ⚠️ por aclarar" if p["por_aclarar"] else ""
        lineas.append(
            f"P{p['numero']} · {p['hora']} · {p['cliente']} · {p['concepto']} {pesos(p['monto'])} · "
            f"{p['metodo']} · {p['reportado_por']}{por_aclarar}"
        )
    if cierre["por_metodo_pago"]:
        lineas.append("Por método: " + " · ".join(
            f"{m.capitalize()} {pesos(v)}" for m, v in cierre["por_metodo_pago"].items()))
    return lineas


def texto_pagos_dia(db: Session, fecha: date | None = None) -> str:
    """Quién pagó un día: la lista de pagos (cliente, concepto, monto, método), no solo el total."""
    fecha = fecha or fechas.hoy()
    datos = gym.datos_dia(db, fecha)
    cuando = "hoy" if fecha == fechas.hoy() else f"del {fecha.strftime('%d/%m/%Y')}"
    if not datos["pagos"]:
        return f"💰 No se registraron pagos {cuando}."
    return "\n".join([f"💰 Pagos {cuando}"] + _lineas_pagos(datos, "")[0:])


def _mensajes_del_dia(db: Session, fecha: date, tipo: str) -> int:
    inicio, fin = fechas.limites_del_dia(fecha)
    return (db.query(sqlfunc.count(MensajeRaw.id))
            .filter(MensajeRaw.tipo == tipo, MensajeRaw.timestamp >= inicio, MensajeRaw.timestamp < fin)
            .scalar() or 0)


def generar_reporte_dia(db: Session, fecha: date | None = None) -> str:
    """
    El reporte de fin de día: todo lo que se hizo, con el número de cada cosa
    (P45 = pago, D12 = duda) para poder anularla o responderla desde el grupo.
    """
    fecha = fecha or fechas.hoy()
    inicio, fin = fechas.limites_del_dia(fecha)
    zona = fechas.ZONA_HORARIA
    lineas = [f"📋 Reporte del {fecha.strftime('%d/%m/%Y')}"]

    # lo que depende de la base (pagos, anulados, deudas) viene de gym; las dudas siguen locales
    datos = gym.datos_dia(db, fecha)
    cierre = datos["cierre"]
    pagos, anulados, deudas = datos["pagos"], datos["anulados"], datos["deudas"]

    lineas.append("")
    lineas += _lineas_pagos(datos, "No se registraron pagos hoy.")

    # --- anulaciones hechas hoy (aunque el pago sea de otro día)
    if anulados:
        lineas += ["", f"↩️ Anulados hoy ({len(anulados)})"]
        for e in anulados:
            monto = pesos(e["monto"]) if e.get("monto") else ""
            lineas.append(f"P{e['numero']} · {e['cliente'] or 'Sin cliente'} {monto} · anulado por {e['anulado_por']}")

    # --- deudas nuevas
    if deudas:
        lineas += ["", f"📒 Deudas nuevas ({len(deudas)})"]
        lineas += [f"{d['cliente']} debe {pesos(d['monto'])}" + (f" ({d['concepto']})" if d.get("concepto") else "")
                   for d in deudas]

    # --- dudas: las abiertas (de cualquier día) y las que se resolvieron hoy
    pendientes = get_aclaraciones_pendientes_del_dia(db)
    resueltas = (
        db.query(Aclaracion)
        .filter(Aclaracion.estado == EstadoAclaracion.RESUELTA,
                Aclaracion.resuelto_timestamp >= inicio, Aclaracion.resuelto_timestamp < fin)
        .order_by(Aclaracion.id.asc())
        .all()
    )
    # Sin dudas abiertas ni resueltas hoy, no se muestra nada de dudas (el reporte se mantiene corto).
    # Los vencimientos van en su propio mensaje de la mañana (ver mensaje_de_vencimientos).
    if pendientes or resueltas:
        lineas.append("")
    if pendientes:
        lineas.append(f"❓ Dudas pendientes ({len(pendientes)}) — responde con su número, ej: D{pendientes[0].id} 50 mil mensualidad")
        lineas += [f"D{a.id} · {a.reportado_por}: \"{a.mensaje_original}\" → {a.pregunta_generada}" for a in pendientes]
    if resueltas:
        lineas.append(f"✅ Resueltas hoy: " + ", ".join(f"D{a.id}" for a in resueltas))

    audios = _mensajes_del_dia(db, fecha, "audio")
    imagenes = _mensajes_del_dia(db, fecha, "image")
    if audios:
        lineas += ["", f"🎧 {audios} audio{'s' if audios != 1 else ''} sin procesar hoy — "
                       "escúchalos y revisa si traían un pago"]

    if imagenes:
        lineas += ["", f"🧾 {imagenes} {'imágenes' if imagenes != 1 else 'imagen'} por verificar (comprobantes)",
                   "⚠️ SI ALGUNO DE ESTOS PAGOS NO ENTRÓ A LA CUENTA, ANÚLALO, PORQUE YA ESTÁ REGISTRADO."]

    lineas += ["", "Para anular un pago: anular P<número> o Anular pago de: <nombre>"]
    return "\n".join(lineas)


def mensaje_de_vencimientos(db: Session, dias: int = 3) -> str | None:
    """
    El aviso de la mañana con las membresías que vencen hoy y en los próximos días, aparte del reporte.
    Si no vence ninguna devuelve None: no hay nada que enviar.
    """
    from app.services.consultas import texto_vencimientos
    por_vencer = gym.obtener_membresias_por_vencer(db, days=dias)
    return texto_vencimientos(por_vencer, dias) if por_vencer else None
