# app/services/aclaraciones.py
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from app.models.models import Aclaracion, EstadoAclaracion


def guardar_aclaracion(db: Session, telefono: str, mensaje_original: str,
                        pregunta_generada: str, reportado_por: str) -> Aclaracion:
    aclaracion = Aclaracion(
        telefono=telefono, mensaje_original=mensaje_original,
        pregunta_generada=pregunta_generada, reportado_por=reportado_por,
    )
    db.add(aclaracion)
    db.commit()
    db.refresh(aclaracion)
    return aclaracion


def hay_aclaracion_pendiente(db: Session, telefono: str) -> Aclaracion | None:
    return (
        db.query(Aclaracion)
        .filter_by(telefono=telefono, estado=EstadoAclaracion.PENDIENTE)
        .order_by(Aclaracion.timestamp.desc())
        .first()
    )


def resolver_aclaracion(db: Session, aclaracion_id: int, respuesta: str) -> Aclaracion:
    aclaracion = db.query(Aclaracion).filter_by(id=aclaracion_id).first()
    aclaracion.respuesta = respuesta
    aclaracion.estado = EstadoAclaracion.RESUELTA
    aclaracion.resuelto_timestamp = datetime.now(timezone.utc)
    db.commit()
    db.refresh(aclaracion)
    return aclaracion


def get_aclaraciones_pendientes_del_dia(db: Session) -> list[Aclaracion]:
    """Para el resumen diario -- todo lo que sigue sin resolver."""
    return (
        db.query(Aclaracion)
        .filter_by(estado=EstadoAclaracion.PENDIENTE)
        .order_by(Aclaracion.timestamp.asc())
        .all()
    )

def formatear_resumen_diario(aclaraciones: list) -> str:
    if not aclaraciones:
        return "No hay pendientes de aclaración hoy 🎉"
    lineas = [f"- \"{a.mensaje_original}\" → {a.pregunta_generada}" for a in aclaraciones]
    return "Pendientes por aclarar:\n" + "\n".join(lineas)

def unir_preguntas(dudas: list[dict]) -> str:
    """Junta varias dudas de un mismo mensaje en una sola pregunta."""
    if len(dudas) == 1:
        return dudas[0]["pregunta"]
    return "Necesito aclarar:\n" + "\n".join(f"{i}) {d['pregunta']}" for i, d in enumerate(dudas, 1))