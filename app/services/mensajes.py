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
) -> MensajeRaw:

    mensaje_raw = MensajeRaw(
        telefono=telefono,
        tipo=tipo,
        mensaje=mensaje,
        timestamp=timestamp,
        payload_raw=json.dumps(payload, ensure_ascii=False),
    )

    db.add(mensaje_raw)
    db.flush()

    return mensaje_raw
