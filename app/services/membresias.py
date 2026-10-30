from datetime import date, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import and_, func
from app.models.models import Cliente, Membresia, EstadoMembresia, TipoMembresia, TipoMembresiaEnum
from app.services.eventos import registrar_evento
from app.services import fechas


def crear_periodo_membresia(
    db: Session,
    cliente_id: int,
    tipo_membresia_id: int,
    fecha_inicio: date,
    dias: int,
) -> Membresia:
    fecha_fin = fecha_inicio + timedelta(days=dias)
    membresia = Membresia(
        cliente_id=cliente_id,
        tipo_membresia_id=tipo_membresia_id,
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
        estado=EstadoMembresia.ACTIVA,
    )
    db.add(membresia)
    return membresia


def obtener_tipo_membresia(db: Session, tipo_membresia_id: int) -> TipoMembresia:
    tipo = db.query(TipoMembresia).filter_by(id=tipo_membresia_id, activo=True).first()
    if tipo is None:
        raise ValueError(f"Tipo de membresía id={tipo_membresia_id} no existe o está inactivo")
    return tipo

 
def activar_membresia(
        db: Session, 
        cliente_id: int, 
        tipo_membresia_id: int,
        reportado_por: str,
        mensaje_original: str,
        pago_id: int | None = None,
        fecha_inicio: date | None = None,
) -> Membresia:
    """fecha_inicio: solo cuando el mensaje dice desde cuándo empieza (pago tardío de una
    membresía que arrancó antes). La fecha del pago sigue siendo la del mensaje."""
    tipo = obtener_tipo_membresia(db, tipo_membresia_id)

    ultima_membresia = (
        db.query(Membresia)
        .filter(Membresia.cliente_id == cliente_id, Membresia.estado != EstadoMembresia.CANCELADA)
        .order_by(Membresia.fecha_fin.desc())
        .first()
    )

    hoy = fechas.hoy()

    if fecha_inicio is not None:
        if fecha_inicio > hoy:
            raise ValueError("La fecha de inicio no puede ser futura")
        if ultima_membresia is not None and ultima_membresia.fecha_fin >= fecha_inicio:
            raise ValueError(
                f"Se solapa con la membresía anterior, que termina el "
                f"{ultima_membresia.fecha_fin.isoformat()}: una renovación empieza el día siguiente")
        if fecha_inicio + timedelta(days=tipo.dias) < hoy:
            raise ValueError("Con esa fecha de inicio la membresía ya estaría vencida; revísalo a mano")
        fecha_inicio_nueva = fecha_inicio
    elif ultima_membresia is None:
        fecha_inicio_nueva = hoy
    elif ultima_membresia.fecha_fin >= hoy:
        fecha_inicio_nueva = ultima_membresia.fecha_fin + timedelta(days=1)
    else:
        fecha_inicio_nueva = hoy

    nueva_membresia = crear_periodo_membresia(
        db, cliente_id, tipo_membresia_id, fecha_inicio=fecha_inicio_nueva, dias=tipo.dias
    )
    nueva_membresia.pago_id = pago_id
    db.flush()  # para obtener nueva_membresia.id antes del commit
    

    registrar_evento(
        db,
        tipo="MEMBRESIA_ACTIVADA",
        cliente_id=cliente_id,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
        estado="CONFIRMADO",
    )
    return nueva_membresia


def get_membresia_estado(db: Session, cliente_id: int) -> dict:
    ultima_membresia = (
        db.query(Membresia)
        .filter(Membresia.cliente_id == cliente_id, Membresia.estado != EstadoMembresia.CANCELADA)
        .order_by(Membresia.fecha_fin.desc())
        .first()
    )

    if ultima_membresia is None:
        return {"estado": "SIN_MEMBRESIA", "fecha_fin": None}

    hoy = fechas.hoy()
    estado = EstadoMembresia.ACTIVA if ultima_membresia.fecha_fin >= hoy else EstadoMembresia.VENCIDA

    return {
        "estado": estado.value,
        "tipo_membresia": ultima_membresia.tipo_membresia.nombre.value,
        "fecha_inicio": ultima_membresia.fecha_inicio,
        "fecha_fin": ultima_membresia.fecha_fin,
        "dias_restantes": (ultima_membresia.fecha_fin - hoy).days,
    }



def obtener_membresias_por_vencer(
    db: Session,
    days: int = 3,
    as_of: date | None = None,
) -> list[dict]:
    """
    Clientes cuya membresía más reciente vence dentro de los próximos `days`
    días contando hoy: con el valor por defecto (3), hoy, mañana y pasado
    mañana. Ordenados por fecha de vencimiento.

    Las que ya vencieron no salen. Solo cuenta la última membresía de cada
    cliente: quien ya renovó no aparece.
    """

    if days < 1:
        raise ValueError("days debe ser al menos 1 (1 = solo hoy)")

    as_of = as_of or fechas.hoy()

    fecha_limite = as_of + timedelta(days=days - 1)

    # Obtener la última fecha_fin de membresía por cliente
    ultima_membresia = (
        db.query(
            Membresia.cliente_id,
            func.max(Membresia.fecha_fin).label("ultima_fecha_fin"),
        )
        .filter(Membresia.estado != EstadoMembresia.CANCELADA)
        .group_by(Membresia.cliente_id)
        .subquery()
    )

    membresias = (
        db.query(Membresia)
        .join(
            ultima_membresia,
            and_(
                Membresia.cliente_id == ultima_membresia.c.cliente_id,
                Membresia.fecha_fin == ultima_membresia.c.ultima_fecha_fin,
            ),
        )
        .filter(
            Membresia.estado != EstadoMembresia.CANCELADA,
            Membresia.fecha_fin >= as_of,
            Membresia.fecha_fin <= fecha_limite,
        )
        .order_by(Membresia.fecha_fin.asc())
        .all()
    )

    return [
        {
            "cliente_id": membresia.cliente_id,
            "cliente_nombre": membresia.cliente.nombre,
            "telefono": membresia.cliente.telefono,
            "membresia_id": membresia.id,
            "fecha_fin": membresia.fecha_fin,
            "dias_restantes": (
                membresia.fecha_fin - as_of
            ).days,
            "tipo_membresia": (
                membresia.tipo_membresia.nombre.value
                if membresia.tipo_membresia
                else None
            ),
        }
        for membresia in membresias
    ]
##Para actualizar fecha de inicio y fin de una membresía creada por un pago, dejando registro del cambio en un evento en 
## caso de que no concuerden las fechas.
def corregir_inicio_membresia(
    db: Session,
    pago_id: int,
    nueva_fecha_inicio: date,
    reportado_por: str,
    motivo: str,
    commit: bool = True,
) -> Membresia:
    """Mueve fecha_inicio y fecha_fin de la membresía creada por un pago.
    El pago no se toca; el cambio queda como evento con valores anterior y nuevo.
    La corrección la aprueba una persona; estas validaciones solo evitan que un
    error aprobado deje datos inconsistentes (no ajustan la fecha por su cuenta)."""
    if nueva_fecha_inicio > fechas.hoy():
        raise ValueError("La nueva fecha de inicio no puede ser futura")

    membresias = (
        db.query(Membresia)
        .filter(Membresia.pago_id == pago_id, Membresia.estado != EstadoMembresia.CANCELADA)
        .all()
    )
    if not membresias:
        raise ValueError(f"El pago {pago_id} no generó ninguna membresía")
    if len(membresias) > 1:
        raise ValueError(f"El pago {pago_id} generó varias membresías; corrígelo a mano")
    m = membresias[0]

    posterior = (
        db.query(Membresia)
        .filter(Membresia.cliente_id == m.cliente_id, Membresia.id != m.id,
                Membresia.estado != EstadoMembresia.CANCELADA, Membresia.fecha_fin > m.fecha_fin)
        .first()
    )
    if posterior is not None:
        raise ValueError("Esa membresía ya tiene otra posterior; corrígelo a mano")

    # renovación: si el cliente tenía otra membresía, la nueva no puede empezar
    # antes de que esa termine (se solaparían)
    previa = (
        db.query(Membresia)
        .filter(Membresia.cliente_id == m.cliente_id, Membresia.id != m.id,
                Membresia.estado != EstadoMembresia.CANCELADA)
        .order_by(Membresia.fecha_fin.desc())
        .first()
    )
    if previa is not None and nueva_fecha_inicio <= previa.fecha_fin:
        raise ValueError(
            f"Se solapa con la membresía anterior, que termina el {previa.fecha_fin.isoformat()}: "
            f"es una renovación y empieza el día siguiente"
        )

    tipo = db.get(TipoMembresia, m.tipo_membresia_id)
    anterior = {"fecha_inicio": m.fecha_inicio.isoformat(), "fecha_fin": m.fecha_fin.isoformat()}
    m.fecha_inicio = nueva_fecha_inicio
    m.fecha_fin = nueva_fecha_inicio + timedelta(days=tipo.dias)

    registrar_evento(
        db,
        tipo="MEMBRESIA_FECHA_CORREGIDA",
        cliente_id=m.cliente_id,
        reportado_por=reportado_por,
        mensaje_original=motivo,
        estado="CONFIRMADO",
        ref_pago_id=pago_id,
        datos={"anterior": anterior,
               "nueva": {"fecha_inicio": m.fecha_inicio.isoformat(), "fecha_fin": m.fecha_fin.isoformat()}},
    )
    if commit:
        db.commit()
        db.refresh(m)
    else:
        db.flush()
    return m