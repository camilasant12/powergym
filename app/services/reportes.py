from datetime import date
from decimal import Decimal
from sqlalchemy import func as sqlfunc
from sqlalchemy.orm import Session
from app.models.models import (
    Aclaracion, Cliente, Deuda, EstadoAclaracion, EstadoDeuda, EstadoPago, Evento, Pago,
)
from app.services import fechas
from app.services.aclaraciones import get_aclaraciones_pendientes_del_dia
from app.services.formato import pesos
from app.services.membresias import obtener_membresias_por_vencer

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


def generar_reporte_dia(db: Session, fecha: date | None = None) -> str:
    """
    El reporte de fin de día: todo lo que se hizo, con el número de cada cosa
    (P45 = pago, D12 = duda) para poder anularla o responderla desde el grupo.
    """
    fecha = fecha or fechas.hoy()
    inicio, fin = fechas.limites_del_dia(fecha)
    zona = fechas.ZONA_HORARIA
    lineas = [f"📋 Reporte del {fecha.strftime('%d/%m/%Y')}"]

    # --- pagos del día (los anulados salen más abajo, no se cuentan aquí)
    pagos = (
        db.query(Pago)
        .filter(Pago.timestamp >= inicio, Pago.timestamp < fin, Pago.estado != EstadoPago.ANULADO)
        .order_by(Pago.timestamp.asc())
        .all()
    )
    ids_clientes = {p.cliente_id for p in pagos if p.cliente_id}
    nombres = {c.id: c.nombre for c in db.query(Cliente).filter(Cliente.id.in_(ids_clientes))} if ids_clientes else {}
    cierre = get_cierre_diario(db, fecha)

    lineas.append("")
    if pagos:
        lineas.append(f"💰 Pagos ({len(pagos)}) · total {pesos(cierre['total_general'])}")
        for p in pagos:
            por_aclarar = " ⚠️ por aclarar" if p.estado == EstadoPago.PENDIENTE_ACLARACION else ""
            lineas.append(
                f"P{p.id} · {p.timestamp.astimezone(zona).strftime('%H:%M')} · "
                f"{nombres.get(p.cliente_id, 'Sin cliente')} · {_concepto_de(p)} {pesos(p.monto_total)} · "
                f"{p.metodo_pago.value.capitalize()} · {p.reportado_por}{por_aclarar}"
            )
        if cierre["por_metodo_pago"]:
            lineas.append("Por método: " + " · ".join(
                f"{m.capitalize()} {pesos(v)}" for m, v in cierre["por_metodo_pago"].items()))
    else:
        lineas.append("💰 No se registraron pagos hoy.")

    # --- anulaciones hechas hoy (aunque el pago sea de otro día)
    anulaciones = (
        db.query(Evento)
        .filter(Evento.tipo == "PAGO_ANULADO", Evento.timestamp >= inicio, Evento.timestamp < fin)
        .order_by(Evento.timestamp.asc())
        .all()
    )
    if anulaciones:
        lineas += ["", f"↩️ Anulados hoy ({len(anulaciones)})"]
        for e in anulaciones:
            d = e.datos or {}
            monto = pesos(d["monto"]) if d.get("monto") else ""
            lineas.append(f"P{e.ref_pago_id} · {d.get('cliente') or 'Sin cliente'} {monto} · anulado por {e.reportado_por}")

    # --- deudas nuevas
    deudas = (
        db.query(Deuda)
        .filter(Deuda.fecha >= inicio, Deuda.fecha < fin, Deuda.estado != EstadoDeuda.ANULADA)
        .order_by(Deuda.fecha.asc())
        .all()
    )
    if deudas:
        lineas += ["", f"📒 Deudas nuevas ({len(deudas)})"]
        lineas += [f"{d.cliente.nombre} debe {pesos(d.monto)}" + (f" ({d.concepto})" if d.concepto else "")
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
    lineas.append("")
    if pendientes:
        lineas.append(f"❓ Dudas pendientes ({len(pendientes)}) — responde con su número, ej: D{pendientes[0].id} 50 mil mensualidad")
        lineas += [f"D{a.id} · {a.reportado_por}: \"{a.mensaje_original}\" → {a.pregunta_generada}" for a in pendientes]
    else:
        lineas.append("❓ No hay dudas pendientes 🎉")
    if resueltas:
        lineas.append(f"✅ Resueltas hoy: " + ", ".join(f"D{a.id}" for a in resueltas))

    # --- membresías por vencer
    por_vencer = obtener_membresias_por_vencer(db)
    if por_vencer:
        lineas += ["", f"⏳ Por vencer ({len(por_vencer)})"]
        lineas += [f"{m['cliente_nombre']} · vence {m['fecha_fin'].strftime('%d/%m')}"
                   f" ({'hoy' if m['dias_restantes'] == 0 else str(m['dias_restantes']) + ' d'})"
                   for m in por_vencer]

    lineas += ["", "Para anular un pago: anular P<número>"]
    return "\n".join(lineas)
