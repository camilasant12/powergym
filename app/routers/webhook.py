from fastapi import APIRouter, Request, HTTPException, Query
import os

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
async def recibir_mensaje(request: Request):
    data = await request.json()

    try:
        value = data["entry"][0]["changes"][0]["value"]

        mensaje = value["messages"][0]

        telefono = mensaje["from"]
        tipo = mensaje["type"]

        if tipo == "text":
            texto = mensaje["text"]["body"]

            print("MENSAJE RECIBIDO")
            print("Teléfono:", telefono)
            print("Texto:", texto)

    except (KeyError, IndexError):
        print("Webhook recibido, pero no contiene un mensaje de texto")

    return {"status": "ok"}