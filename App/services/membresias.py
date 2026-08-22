from datetime import date, timedelta
from sqlalchemy.orm import Session
from App.models.models import Membresia, EstadoMembresia, TipoMembresia, TipoMembresiaEnum


def _crear_periodo_membresia(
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


def _get_tipo_membresia(db: Session, tipo_membresia_id: int) -> TipoMembresia:
    tipo = db.query(TipoMembresia).filter_by(id=tipo_membresia_id, activo=True).first()
    if tipo is None:
        raise ValueError(f"Tipo de membresía id={tipo_membresia_id} no existe o está inactivo")
    return tipo


def registrar_membresia(db: Session, cliente_id: int, tipo_membresia_id: int) -> Membresia:
    tipo = _get_tipo_membresia(db, tipo_membresia_id)
    membresia = _crear_periodo_membresia(
        db, cliente_id, tipo_membresia_id, fecha_inicio=date.today(), dias=tipo.dias
    )
    db.commit()
    db.refresh(membresia)
    return membresia


def renovar_membresia(db: Session, cliente_id: int, tipo_membresia_id: int) -> Membresia:
    tipo = _get_tipo_membresia(db, tipo_membresia_id)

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

    nueva_membresia = _crear_periodo_membresia(
        db, cliente_id, tipo_membresia_id, fecha_inicio=fecha_inicio_nueva, dias=tipo.dias
    )
    db.commit()
    db.refresh(nueva_membresia)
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