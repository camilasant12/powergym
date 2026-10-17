from datetime import datetime, timezone
import json
import os

from fastapi import APIRouter, Depends, Request, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.comandos import detectar_comando, ejecutar_comando
from app.services.mensajes import guardar_mensaje_raw
from app.services.confirmaciones import hay_accion_pendiente, procesar_respuesta_confirmacion
from app.services.agente import manejar_resultado_agente, procesar_mensaje_con_agente, procesar_respuesta_aclaracion
from app.services.aclaraciones import hay_aclaracion_pendiente, resolver_aclaracion
from app.services.whatsapp import nombre_del_equipo

router = APIRouter(
    prefix="/webhook",
    tags=["WhatsApp"],
)

VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN")


@router.get("")
def verificar_webhook(
    mode: str = Query(alias="hub.mode"),
    token: str = Query(alias="hub.verify_token"),
    challenge: str = Query(alias="hub.challenge"),
):
    if mode == "subscribe" and token == VERIFY_TOKEN:
        return int(challenge)

    raise HTTPException(
        status_code=403,
        detail="Token de verificación incorrecto",
    )


@router.post("")
async def recibir_mensaje(
    request: Request,
    db: Session = Depends(get_db),
):
    data = await request.json()

    try:
        value = data["entry"][0]["changes"][0]["value"]
        mensaje_whatsapp = value["messages"][0]
        telefono = mensaje_whatsapp["from"]
        tipo = mensaje_whatsapp["type"]
        timestamp = datetime.fromtimestamp(
            int(mensaje_whatsapp["timestamp"]),
            tz=timezone.utc,
        )

        # descomentar las siguientes líneas si quieres filtrar los números autorizados
        # if not numero_autorizado(telefono):
        #     print("Mensaje ignorado: número no autorizado")
        #     return {"status": "ignored"}

        if tipo == "text":
            contenido = mensaje_whatsapp["text"]["body"]
        else:
            contenido_tipo = mensaje_whatsapp.get(tipo)
            contenido = (
                json.dumps(contenido_tipo, ensure_ascii=False)
                if contenido_tipo is not None
                else json.dumps(mensaje_whatsapp, ensure_ascii=False)
            )

        # todo mensaje entrante se guarda crudo antes de procesarlo, para tener
        # trazabilidad aunque el agente o las aclaraciones fallen después.
        guardar_mensaje_raw(
            db=db,
            telefono=telefono,
            tipo=tipo,
            mensaje=contenido,
            timestamp=timestamp,
            payload=data,
        )
        db.commit()
        print("MENSAJE GUARDADO")
        print(telefono, tipo, contenido)

        if tipo == "text":
            # en pagos, deudas y eventos queda el nombre (Guillén, Betty, Nana), no el número
            reportado_por = nombre_del_equipo(telefono)

            # 1. ¿Hay una aclaración esperando respuesta? -- máxima prioridad,
            #    porque el mensaje que llega probablemente responde a eso.
            aclaracion_pendiente = hay_aclaracion_pendiente(db, telefono)
            if aclaracion_pendiente is not None:
                resolver_aclaracion(db, aclaracion_pendiente.id, respuesta=contenido)
                resultado_agente = procesar_respuesta_aclaracion(
                    db, aclaracion_pendiente, contenido, reportado_por=reportado_por
                )
                resultado_final = manejar_resultado_agente(
                    db, resultado_agente, telefono=telefono, contenido=contenido, reportado_por=reportado_por
                )
                print(f"ACLARACIÓN PROCESADA: {resultado_final}")
                return resultado_final

            # 2. ¿Hay una acción esperando confirmación (sí/no)?
            accion_pendiente = hay_accion_pendiente(db, telefono)
            if accion_pendiente is not None:
                resultado_confirmacion = procesar_respuesta_confirmacion(db, telefono, contenido)
                if resultado_confirmacion["tipo"] == "ejecutada":
                    print(f"ACCIÓN CONFIRMADA Y EJECUTADA: {resultado_confirmacion['resultado']}")
                    return {"status": "accion_ejecutada"}
                elif resultado_confirmacion["tipo"] == "rechazada":
                    print("ACCIÓN RECHAZADA POR EL USUARIO")
                    return {"status": "accion_rechazada"}
                # si es "no_es_respuesta", cae al flujo normal de abajo (no hacemos return)

            # 3. Comando fijo (cierre, deudores, etc.) -- solo si no hay nada pendiente
            comando = detectar_comando(contenido)
            if comando is not None:
                respuesta = ejecutar_comando(db, comando)
                print(f"COMANDO DETECTADO: {comando} -> {respuesta}")
                return {"status": "comando_resuelto", "comando": comando.value}

            # 4. Mensaje nuevo normal -- pasa al agente
            resultado_agente = procesar_mensaje_con_agente(db, contenido, reportado_por=reportado_por)
            resultado_final = manejar_resultado_agente(
                db, resultado_agente, telefono=telefono, contenido=contenido, reportado_por=reportado_por
            )
            print(f"MENSAJE PROCESADO: {resultado_final}")
            return resultado_final

        # tipo distinto de "text" (imagen, audio, etc.) -- ya quedó guardado crudo,
        # el pipeline multimodal (Fase 5) todavía no lo procesa.

    except (KeyError, IndexError, TypeError, ValueError):
        db.rollback()
        return {"status": "ignored"}

    return {"status": "ok", "tipo": tipo}
