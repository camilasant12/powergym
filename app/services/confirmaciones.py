# app/services/confirmaciones.py
from sqlalchemy.orm import Session
from app.models.models import AccionPendiente, EstadoAccionPendiente
from app.services.agente_tools import ejecutar_tool

PALABRAS_CONFIRMACION = {"si", "sí", "confirmo", "dale", "ok", "listo", "correcto"}
PALABRAS_RECHAZO = {"no", "cancela", "cancelar", "mal", "incorrecto"}


def guardar_accion_pendiente(db: Session, telefono: str, tool: str, argumentos: dict,
                               mensaje_original: str, reportado_por: str) -> AccionPendiente:
    # Si ya había una pendiente sin resolver para este número, la marcamos expirada --
    # solo la más reciente es válida, para no confirmar por error una acción vieja.
    pendientes_previas = (
        db.query(AccionPendiente)
        .filter_by(telefono=telefono, estado=EstadoAccionPendiente.ESPERANDO_CONFIRMACION)
        .all()
    )
    for p in pendientes_previas:
        p.estado = EstadoAccionPendiente.EXPIRADA

    accion = AccionPendiente(
        telefono=telefono, tool=tool, argumentos=argumentos,
        mensaje_original=mensaje_original, reportado_por=reportado_por,
    )
    db.add(accion)
    db.commit()
    db.refresh(accion)
    return accion


def hay_accion_pendiente(db: Session, telefono: str) -> AccionPendiente | None:
    return (
        db.query(AccionPendiente)
        .filter_by(telefono=telefono, estado=EstadoAccionPendiente.ESPERANDO_CONFIRMACION)
        .order_by(AccionPendiente.timestamp.desc())
        .first()
    )


def procesar_respuesta_confirmacion(db: Session, telefono: str, texto: str) -> dict:
    """
    Se llama SOLO cuando ya se confirmó que hay una acción pendiente para este
    número. Interpreta la respuesta como sí/no y actúa en consecuencia.
    """
    accion = hay_accion_pendiente(db, telefono)
    texto_normalizado = texto.strip().lower()

    if texto_normalizado in PALABRAS_CONFIRMACION:
        resultado = ejecutar_tool(
            db, accion.tool, accion.argumentos, mensaje_original=accion.mensaje_original
        )
        accion.estado = EstadoAccionPendiente.CONFIRMADA
        db.commit()
        return {"tipo": "ejecutada", "resultado": resultado}

    elif texto_normalizado in PALABRAS_RECHAZO:
        accion.estado = EstadoAccionPendiente.RECHAZADA
        db.commit()
        return {"tipo": "rechazada"}

    else:
        # No fue ni sí ni no -- probablemente es una corrección o un mensaje nuevo,
        # no una respuesta a la confirmación. La dejamos pendiente y tratamos esto
        # como un mensaje nuevo normal.
        return {"tipo": "no_es_respuesta"}