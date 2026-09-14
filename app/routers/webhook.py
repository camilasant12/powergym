from datetime import datetime, timezone
import json
import os

from fastapi import APIRouter, Depends, Request, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.comandos import detectar_comando, ejecutar_comando
from app.services.mensajes import guardar_mensaje_raw
from tests.conftest import db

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

        #descomentar las siguientes líneas si quieres filtrar los números autorizados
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

        ##Esto es para detectar si el mensaje es un comando conocido y ejecutarlo y no ponerle toda la 
        ##carga al modelo IA
        if tipo == "text":
            comando = detectar_comando(contenido)
            if comando is not None:
                respuesta = ejecutar_comando(db, comando)
                print(f"COMANDO DETECTADO: {comando} -> {respuesta}")
                # aquí, en el futuro (Fase 3 completa), se envía `respuesta`
                # de vuelta por la API de WhatsApp. Por ahora, solo la logueamos.
                return {"status": "comando_resuelto", "comando": comando.value}
        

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

    except (KeyError, IndexError, TypeError, ValueError):
        db.rollback()
        return {"status": "ignored"}

    return {"status": "ok", "tipo": tipo}
