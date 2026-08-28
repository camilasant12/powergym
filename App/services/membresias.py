from datetime import date, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import and_, func
from App.models.models import Cliente, Membresia, EstadoMembresia, TipoMembresia, TipoMembresiaEnum
from App.services.eventos import registrar_evento 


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
        mensaje_original: str
) -> Membresia:
    tipo = obtener_tipo_membresia(db, tipo_membresia_id)

    ultima_membresia = (
        db.query(Membresia)
        .filter(Membresia.cliente_id == cliente_id)
        .order_by(Membresia.fecha_fin.desc())
        .first()
    )

    hoy = date.today()

    if ultima_membresia is None:
        fecha_inicio_nueva = hoy
    elif ultima_membresia.fecha_fin >= hoy:
        fecha_inicio_nueva = ultima_membresia.fecha_fin + timedelta(days=1)
    else:
        fecha_inicio_nueva = hoy

    nueva_membresia = crear_periodo_membresia(
        db, cliente_id, tipo_membresia_id, fecha_inicio=fecha_inicio_nueva, dias=tipo.dias
    )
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
        .filter(Membresia.cliente_id == cliente_id)
        .order_by(Membresia.fecha_fin.desc())
        .first()
    )

    if ultima_membresia is None:
        return {"estado": "SIN_MEMBRESIA", "fecha_fin": None}

    hoy = date.today()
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
    days: int = 7,
    as_of: date | None = None,
) -> list[dict]:
    """
    Devuelve clientes cuya membresía más reciente:
    - ya venció
    - o vencerá dentro de los próximos `days` días.

    Solo considera la última membresía registrada de cada cliente.
    """

    if days < 0:
        raise ValueError("days no puede ser negativo")

    as_of = as_of or date.today()

    fecha_limite = as_of + timedelta(days=days)

    # Obtener la última fecha_fin de membresía por cliente
    ultima_membresia = (
        db.query(
            Membresia.cliente_id,
            func.max(Membresia.fecha_fin).label("ultima_fecha_fin"),
        )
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
            Membresia.fecha_fin <= fecha_limite
        )
        .order_by(Membresia.fecha_fin.asc())
        .all()
    )

    return [
        {
            "cliente_id": membresia.cliente_id,
            "nombre": membresia.cliente.nombre,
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
            "estado": membresia.estado.value,
        }
        for membresia in membresias
    ]