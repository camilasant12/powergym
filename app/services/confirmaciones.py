# app/services/confirmaciones.py
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session
from app.models.models import AccionPendiente, EstadoAccionPendiente
from app.services.agente_tools import ejecutar_tool
from app.services.aclaraciones import guardar_dudas

def confirmar_acciones() -> bool:
    """
    CONFIRMAR_ACCIONES=false: los mensajes claros se registran directo, sin pedir sí/no
    (el bot no escribe nada; queda en el reporte del día y se puede anular con 'anular P45').
    Por defecto (true) siempre se pide confirmación: apagarla es una decisión de María Camila
    cuando el modelo ya demostró que acierta con mensajes reales.
    """
    return os.getenv("CONFIRMAR_ACCIONES", "true").strip().lower() not in {"false", "0", "no", "off"}


PALABRAS_CONFIRMACION = {"si", "sí", "confirmo", "dale", "ok", "listo", "correcto"}
PALABRAS_RECHAZO = {"no", "cancela", "cancelar", "mal", "incorrecto"}

# Cuando el admin responde por OTRA persona usamos palabras más estrictas: en un grupo
# "ok" o "dale" son charla normal ("ok, entendido") y no deben registrar un pago ajeno.
PALABRAS_CONFIRMACION_ADMIN = {"si", "sí", "confirmo"}
PALABRAS_RECHAZO_ADMIN = {"no", "cancela", "cancelar"}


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


def procesar_respuesta_confirmacion(db: Session, telefono: str, texto: str,
                                    accion: AccionPendiente | None = None) -> dict:
    """
    Se llama SOLO cuando ya se confirmó que hay una acción pendiente para este
    número. Interpreta la respuesta como sí/no y actúa en consecuencia.
    `accion` solo se pasa cuando el admin responde por otra persona (ver abajo).
    """
    accion = accion or hay_accion_pendiente(db, telefono)
    texto_normalizado = texto.strip().lower()

    if texto_normalizado in PALABRAS_CONFIRMACION:
        if accion.tool == "lote":
            return _ejecutar_lote(db, accion, telefono)
        
        accion_id = accion.id
        try:
            resultado = ejecutar_tool(
                db, accion.tool, accion.argumentos, mensaje_original=accion.mensaje_original
            )
        except Exception as e:
            # Si no se pudo registrar, hay que decirlo: el webhook traga los ValueError como
            # "ignored" y el equipo creería que el pago quedó. La acción se descarta para que
            # un "ok" posterior no la reintente por sorpresa.
            db.rollback()
            fallida = db.get(AccionPendiente, accion_id)
            fallida.estado = EstadoAccionPendiente.EXPIRADA
            db.commit()
            return {"tipo": "error", "mensaje_bot": (
                f"⚠️ No pude registrar eso ({e}). Repórtalo de nuevo o corrígelo en el dashboard.")}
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

def acciones_pendientes_de_otros(db: Session, telefono_admin: str,
                                 ahora: datetime | None = None) -> list[AccionPendiente]:
    """
    Acciones de OTRAS personas que siguen esperando confirmación y son recientes.
    Solo las recientes: una pendiente de la mañana no debe poder confirmarse de noche
    con un "sí" suelto. La ventana se configura con CONFIRMACION_ADMIN_MINUTOS (60 por defecto).
    """
    ahora = ahora or datetime.now(timezone.utc)
    limite = ahora - timedelta(minutes=int(os.getenv("CONFIRMACION_ADMIN_MINUTOS", "60")))
    return (
        db.query(AccionPendiente)
        .filter(
            AccionPendiente.estado == EstadoAccionPendiente.ESPERANDO_CONFIRMACION,
            AccionPendiente.telefono != telefono_admin,
            AccionPendiente.timestamp >= limite,
        )
        .order_by(AccionPendiente.timestamp.desc())
        .all()
    )


def procesar_confirmacion_admin(db: Session, telefono_admin: str, texto: str,
                                ahora: datetime | None = None) -> dict:
    """
    El admin (Betty) confirma o cancela lo que reportó otra persona. Solo actúa si:
      - dijo una palabra explícita (sí / confirmo / no / cancela), y
      - hay UNA sola acción reciente de otro esperando confirmación.
    Con varias no adivina cuál: avisa. Todo lo demás se trata como mensaje normal.
    """
    t = texto.strip().lower()
    if t not in PALABRAS_CONFIRMACION_ADMIN | PALABRAS_RECHAZO_ADMIN:
        return {"tipo": "no_es_respuesta"}

    pendientes = acciones_pendientes_de_otros(db, telefono_admin, ahora=ahora)
    if not pendientes:
        return {"tipo": "no_es_respuesta"}
    if len(pendientes) > 1:
        quienes = ", ".join(sorted({p.reportado_por for p in pendientes}))
        return {"tipo": "varias_pendientes", "mensaje_bot": (
            f"Hay {len(pendientes)} acciones esperando confirmación ({quienes}). "
            "Que cada quien confirme la suya desde su teléfono."
        )}

    accion = pendientes[0]
    # se resuelve a nombre del dueño de la acción (su teléfono), no del admin
    return procesar_respuesta_confirmacion(db, accion.telefono, texto, accion=accion)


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
    ids_dudas = []
    if dudas:
        # cada duda queda como su propia Aclaracion (con su número D12) y no se pregunta en el
        # grupo: va al reporte de la noche. Solo guarda el fragmento dudoso, para que al
        # responder no se vuelvan a proponer operaciones que ya quedaron registradas.
        creadas = guardar_dudas(db, telefono=telefono, dudas=dudas, reportado_por=accion.reportado_por)
        ids_dudas = [a.id for a in creadas]
        etiquetas = ", ".join(f"D{i}" for i in ids_dudas)
        partes.append(f"Quedan {len(ids_dudas)} {'duda' if len(ids_dudas) == 1 else 'dudas'} "
                      f"para el reporte de la noche ({etiquetas}).")
    return {"tipo": "ejecutada", "resultado": resultados, "mensaje_bot": " ".join(partes),
            "fallidas": len(fallidas), "dudas_ids": ids_dudas}