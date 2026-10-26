# app/services/aclaraciones.py
import re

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
    """Las dudas pendientes, cada una con su número (D12) para responderla sin ambigüedad."""
    if not aclaraciones:
        return "No hay dudas pendientes 🎉"
    lineas = [
        f"D{a.id} · {a.reportado_por}: \"{a.mensaje_original}\" → {a.pregunta_generada}"
        for a in aclaraciones
    ]
    return ("Dudas pendientes (responde con su número, ej: D12 50 mil mensualidad):\n"
            + "\n".join(lineas))


# "D12 50 mil mensualidad" / "d12: 50 mil". Sin espacio entre la D y el número, para no
# confundirlo con charla normal.
_RESPUESTA_DUDA = re.compile(r"^\s*d(\d+)\b[\s:.,;\-–]*(.*)$", re.IGNORECASE | re.DOTALL)


def detectar_respuesta_duda(texto: str) -> tuple[int, str] | None:
    """(id de la duda, texto de la respuesta) si el mensaje empieza con D<número>; si no, None."""
    m = _RESPUESTA_DUDA.match(texto)
    return (int(m.group(1)), m.group(2).strip()) if m else None


def guardar_dudas(db: Session, telefono: str, dudas: list[dict], reportado_por: str,
                  mensaje_por_defecto: str | None = None) -> list[Aclaracion]:
    """
    Una Aclaracion por cada duda, para que cada una tenga su propio número y su propio estado.
    Cada duda guarda el fragmento del mensaje al que se refiere (texto_afectado); si no lo
    trae, el mensaje completo. Al responderla solo se reprocesa ese fragmento, no lo que
    ya quedó registrado.
    """
    return [
        guardar_aclaracion(
            db, telefono=telefono,
            mensaje_original=d.get("texto_afectado") or mensaje_por_defecto or d["pregunta"],
            pregunta_generada=d["pregunta"], reportado_por=reportado_por,
        )
        for d in dudas
    ]

def unir_preguntas(dudas: list[dict]) -> str:
    """Junta varias dudas de un mismo mensaje en una sola pregunta."""
    if len(dudas) == 1:
        return dudas[0]["pregunta"]
    return "Necesito aclarar:\n" + "\n".join(f"{i}) {d['pregunta']}" for i, d in enumerate(dudas, 1))