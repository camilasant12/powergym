# app/services/anulaciones.py
"""
Anular un pago registrado por error.

Nada se borra (el libro de pagos es auditable): el pago pasa a ANULADO y deja de contar
en cierres, consultas y vencimientos. Lo que ese pago había generado se deshace con él:
  - la membresía que activó pasa a CANCELADA (ya no cuenta para vencimientos ni encadenar)
  - el saldo pendiente de un pago parcial pasa a ANULADA
Queda un Evento PAGO_ANULADO con quién, cuándo y qué se deshizo.
"""
import re
from sqlalchemy.orm import Session

from app.models.models import (
    Cliente, Deuda, EstadoDeuda, EstadoMembresia, EstadoPago, Membresia, Pago,
)
from app.services import gym
from app.services.eventos import registrar_evento
from app.services.formato import pesos
from app.services.whatsapp import es_admin, nombre_del_equipo

# "anular 45" / "anular P45" (el reporte del día muestra los pagos como P45)
_ANULAR = re.compile(r"^\s*anular\s+p?\s*(\d+)\s*$", re.IGNORECASE)


def detectar_anulacion(texto: str) -> int | None:
    """Devuelve el id del pago si el mensaje es exactamente 'anular P45'; si no, None."""
    m = _ANULAR.match(texto)
    return int(m.group(1)) if m else None


# "Anular pago Laura Juliana Trujillo": quiere anular pero sin el número. No se le pregunta al modelo: se le muestran
# los pagos de esa persona con su número para que escriba "Anular P293".
_ANULAR_POR_NOMBRE = re.compile(
    r"^\s*(?:anular|anula|cancelar|cancela|borrar|borra|eliminar|elimina)\s+(?:el\s+|la\s+|un\s+|una\s+)?"
    r"(?:pago|abono|mensualidad|membres[ií]a)\s+(?:de\s*:\s*|de\s+|a\s+)?(?P<nombre>[^\d\n]{2,60}?)\s*$", re.IGNORECASE)


def detectar_anulacion_por_nombre(texto: str) -> str | None:
    """El nombre, si el mensaje es 'anular pago <nombre>' (sin número de pago); si no, None."""
    m = _ANULAR_POR_NOMBRE.match(texto or "")
    return m.group("nombre").strip() if m else None


def ayuda_anular(db: Session, nombre: str) -> dict:
    """Respuesta a 'anular pago <nombre>': los pagos de esa persona con su número."""
    clientes = gym.buscar_cliente(db, nombre_buscado=nombre)
    if not clientes:
        texto = f"No encuentro a {nombre}. Para anular escribe «Anular P<número>» (el número sale en «reporte»)."
    elif len(clientes) > 1:
        nombres = ", ".join(c.nombre for c in clientes[:5])
        texto = f"Hay varias personas parecidas a «{nombre}»: {nombres}. Escribe «Anular P<número>» (el número sale en «reporte»)."
    else:
        c = clientes[0]
        pagos = [p for p in gym.get_pagos_cliente(db, c.id) if p.get("estado", "CONFIRMADO") == "CONFIRMADO"][:5]
        if not pagos:
            texto = f"{c.nombre} no tiene pagos para anular."
        else:
            lineas = [f"P{p['pago_id']} · {p['fecha']} · {pesos(p['monto_total'])} · "
                      f"{p['lineas'][0].get('concepto') or p['lineas'][0].get('tipo')}" for p in pagos]
            texto = (f"Pagos de {c.nombre}:\n" + "\n".join(lineas)
                     + f"\nPara anular uno escribe «Anular P{pagos[0]['pago_id']}» (con el número del pago).")
    return {"status": "anulacion_ayuda", "mensaje_bot": texto}


def anular_pago(db: Session, pago_id: int, anulado_por: str, motivo: str | None = None,
                commit: bool = True) -> dict:
    pago = db.get(Pago, pago_id)
    if pago is None:
        raise ValueError(f"No existe el pago P{pago_id}")
    if pago.estado == EstadoPago.ANULADO:
        raise ValueError(f"El pago P{pago_id} ya estaba anulado")

    cliente = db.get(Cliente, pago.cliente_id) if pago.cliente_id else None
    pago.estado = EstadoPago.ANULADO

    membresias = (
        db.query(Membresia)
        .filter(Membresia.pago_id == pago.id, Membresia.estado != EstadoMembresia.CANCELADA)
        .all()
    )
    hay_posteriores = False
    for m in membresias:
        m.estado = EstadoMembresia.CANCELADA
        hay_posteriores = hay_posteriores or db.query(Membresia).filter(
            Membresia.cliente_id == m.cliente_id, Membresia.id != m.id,
            Membresia.estado != EstadoMembresia.CANCELADA, Membresia.fecha_inicio > m.fecha_inicio,
        ).first() is not None

    deudas = (
        db.query(Deuda)
        .filter(Deuda.pago_id == pago.id, Deuda.estado == EstadoDeuda.PENDIENTE)
        .all()
    )
    for d in deudas:
        d.estado = EstadoDeuda.ANULADA

    registrar_evento(
        db, tipo="PAGO_ANULADO", cliente_id=pago.cliente_id, reportado_por=anulado_por,
        mensaje_original=motivo, estado="ANULADO", ref_pago_id=pago.id,
        datos={
            "monto": str(pago.monto_total),
            "cliente": cliente.nombre if cliente else None,
            "reportado_por_original": pago.reportado_por,
            "membresias_canceladas": [m.id for m in membresias],
            "deudas_anuladas": [d.id for d in deudas],
            "membresias_posteriores": hay_posteriores,
        },
    )
    if commit:
        db.commit()
        db.refresh(pago)
    else:
        db.flush()
    return {
        "pago": pago,
        "cliente": cliente.nombre if cliente else None,
        "membresias_canceladas": len(membresias),
        "deudas_anuladas": len(deudas),
        "membresias_posteriores": hay_posteriores,
    }


def manejar_anulacion(db: Session, pago_id: int, telefono: str) -> dict:
    """El comando 'anular P45' escrito en el grupo. Puede anular un admin o quien reportó ese pago."""
    quien = nombre_del_equipo(telefono)
    if gym.usar_supabase():
        return _manejar_anulacion_supabase(db, pago_id, telefono, quien)
    pago = db.get(Pago, pago_id)
    if pago is None:
        return {"status": "anulacion_rechazada", "mensaje_bot": f"No encuentro el pago P{pago_id}."}
    if not (es_admin(telefono) or pago.reportado_por == quien):
        return {"status": "anulacion_rechazada", "mensaje_bot": (
            f"P{pago_id} lo reportó {pago.reportado_por}: solo esa persona o un admin puede anularlo.")}
    try:
        r = anular_pago(db, pago_id, anulado_por=quien, motivo=f"Anulado desde WhatsApp por {quien}")
    except ValueError as e:
        db.rollback()
        return {"status": "anulacion_rechazada", "mensaje_bot": str(e) + "."}

    texto = f"↩️ Anulé P{pago_id} ({r['cliente'] or 'sin cliente'}, {pesos(pago.monto_total)})."
    if r["membresias_canceladas"]:
        texto += " Cancelé la membresía que había activado."
    if r["deudas_anuladas"]:
        texto += " Anulé también el saldo pendiente que había generado."
    if r["membresias_posteriores"]:
        texto += " ⚠️ Tiene una membresía posterior: sus fechas no se recalcularon, revísalas."
    return {"status": "pago_anulado", "mensaje_bot": texto}



def _manejar_anulacion_supabase(db: Session, numero: int, telefono: str, quien: str) -> dict:
    info = gym.info_pago(db, numero)
    if info is None:
        return {"status": "anulacion_rechazada", "mensaje_bot": f"No encuentro el pago P{numero}."}
    if not (es_admin(telefono) or info["reportado_por"] == quien):
        return {"status": "anulacion_rechazada", "mensaje_bot": (
            f"P{numero} lo reportó {info['reportado_por']}: solo esa persona o un admin puede anularlo.")}
    try:
        r = gym.anular(db, numero, anulado_por=quien, motivo=f"Anulado desde WhatsApp por {quien}")
    except ValueError as e:
        return {"status": "anulacion_rechazada", "mensaje_bot": str(e) + "."}
    texto = f"↩️ Anulé P{numero} ({r['cliente'] or 'sin cliente'}, {pesos(info['monto'])})."
    if r["membresias_canceladas"]:
        texto += " Cancelé la membresía que había activado."
    if r.get("deuda_reabierta"):
        texto += f" La deuda se reabrió: vuelve a deber {pesos(r['deuda_reabierta'])}."
    if r.get("fechas_recalculadas"):
        n = r["fechas_recalculadas"]
        texto += f" Corrí las fechas de {n} membresía{'s' if n > 1 else ''} posterior{'es' if n > 1 else ''}."
    if r["membresias_posteriores"]:
        texto += " ⚠️ Tiene una membresía posterior: sus fechas no se recalcularon, revísalas."
    return {"status": "pago_anulado", "mensaje_bot": texto}
