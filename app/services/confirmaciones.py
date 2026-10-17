# app/services/confirmaciones.py
from sqlalchemy.orm import Session
from app.models.models import AccionPendiente, EstadoAccionPendiente
from app.services.agente_tools import ejecutar_tool
from app.services.aclaraciones import guardar_aclaracion, unir_preguntas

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
        if accion.tool == "lote":
            return _ejecutar_lote(db, accion, telefono)
        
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

def _ejecutar_lote(db: Session, accion: AccionPendiente, telefono: str) -> dict:
    # Reclamamos la acción ANTES de ejecutar: si llega un segundo "sí" (reintento
    # del webhook), hay_accion_pendiente ya no la encuentra y no se duplica nada.
    accion.estado = EstadoAccionPendiente.CONFIRMADA
    db.commit()

    resultados = []
    for item in accion.argumentos["acciones"]:
        try:
            r = ejecutar_tool(db, item["tool"], item["argumentos"], mensaje_original=accion.mensaje_original)
            resultados.append({"tool": item["tool"], "ok": True, "resultado": r})
        except Exception as e:
            db.rollback()   # un ítem que falla no arrastra a los demás
            resultados.append({"tool": item["tool"], "ok": False, "error": str(e)})

    dudas = accion.argumentos.get("dudas", [])
    partes = [f"Listo: {sum(r['ok'] for r in resultados)} operaciones registradas."]
    fallidas = [r for r in resultados if not r["ok"]]
    if fallidas:
        partes.append(f"No pude registrar {len(fallidas)}: " + "; ".join(f"{r['tool']} ({r['error']})" for r in fallidas))
    if dudas:
        # ahora sí se guarda la aclaración, solo con los fragmentos dudosos, para que al
        # responder no se vuelvan a proponer operaciones que ya quedaron registradas
        fragmentos = " | ".join(d.get("texto_afectado") or d["pregunta"] for d in dudas)
        pregunta = unir_preguntas(dudas)
        guardar_aclaracion(db, telefono=telefono, mensaje_original=fragmentos,
                           pregunta_generada=pregunta, reportado_por=accion.reportado_por)
        partes.append(pregunta)
    return {"tipo": "ejecutada", "resultado": resultados, "mensaje_bot": " ".join(partes)}