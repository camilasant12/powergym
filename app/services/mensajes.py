import json
from datetime import datetime
from sqlalchemy.orm import Session
from app.models.models import MensajeRaw


def guardar_mensaje_raw(
    db: Session,
    telefono: str, 
    tipo: str,
    mensaje: str,
    timestamp: datetime | None,
    payload: dict,
    mensaje_id: str | None = None,
) -> MensajeRaw:

    mensaje_raw = MensajeRaw(
        telefono=telefono,
        tipo=tipo,
        mensaje=mensaje,
        timestamp=timestamp,
        payload_raw=json.dumps(payload, ensure_ascii=False),
        mensaje_id=mensaje_id,
    )

    db.add(mensaje_raw)
    db.flush()

    return mensaje_raw


def mensaje_ya_procesado(db: Session, mensaje_id: str) -> bool:
    """¿Ya guardamos un mensaje con este id de WhatsApp? Es la primera barrera contra duplicados
    (la segunda es la restricción UNIQUE de la columna, por si dos llegan al mismo tiempo)."""
    return db.query(MensajeRaw.id).filter(MensajeRaw.mensaje_id == mensaje_id).first() is not None
