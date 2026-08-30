from datetime import datetime, timezone
import json
import os

from fastapi import APIRouter, Depends, Request, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.mensajes import guardar_mensaje_raw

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
