from datetime import datetime, timezone
import json
import os

from fastapi import APIRouter, Depends, Request, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.comandos import detectar_comando, ejecutar_comando
from app.services.mensajes import guardar_mensaje_raw, mensaje_ya_procesado
from app.services.confirmaciones import hay_accion_pendiente, procesar_respuesta_confirmacion, procesar_confirmacion_admin
from app.services.agente import manejar_resultado_agente, procesar_mensaje_con_agente, resolver_duda
from app.services.aclaraciones import aclaracion_para_respuesta_implicita, detectar_respuesta_duda
from app.services.anulaciones import detectar_anulacion, manejar_anulacion
from app.services.detalle_pago import detectar_consulta_pago, describir_pago
from app.services.whatsapp import (
    es_admin, nombre_del_equipo, numero_autorizado, obtener_numeros_autorizados,
)

router = APIRouter(
    prefix="/webhook",
    tags=["WhatsApp"],
)

VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN")


def _con_respuesta(resultado: dict) -> dict:
    """Agrega 'respuesta': el texto que el bot debe escribir en el chat (None = no decir nada).
    El gateway de WhatsApp lee solo este campo."""
    texto = resultado.get("mensaje_bot")
    if texto is None and resultado.get("status") == "consulta_resuelta":
        contenido = resultado.get("resultado")
        texto = contenido if isinstance(contenido, str) else None
    return {**resultado, "respuesta": texto}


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
        mensaje_id = mensaje_whatsapp.get("id")  # WhatsApp lo manda; curl y pruebas viejas, no
        timestamp = datetime.fromtimestamp(
            int(mensaje_whatsapp["timestamp"]),
            tz=timezone.utc,
        )

        # Con WHATSAPP_ALLOWED_NUMBERS definido, solo responde a esos números (en un grupo
        # puede escribir cualquiera). Sin la variable no filtra, para no romper las pruebas locales.
        if obtener_numeros_autorizados() and not numero_autorizado(telefono):
            print("Mensaje ignorado: número no autorizado")
            return {"status": "ignored"}

        if tipo == "text":
            contenido = mensaje_whatsapp["text"]["body"]
        else:
            contenido_tipo = mensaje_whatsapp.get(tipo)
            contenido = (
                json.dumps(contenido_tipo, ensure_ascii=False)
                if contenido_tipo is not None
                else json.dumps(mensaje_whatsapp, ensure_ascii=False)
            )

        # Idempotencia: WhatsApp (o el gateway tras reiniciarse) puede entregar el mismo mensaje
        # más de una vez. Si ya lo guardamos, no lo procesamos de nuevo ni respondemos nada.
        if mensaje_id and mensaje_ya_procesado(db, mensaje_id):
            print(f"Mensaje duplicado ignorado: {mensaje_id}")
            return {"status": "duplicado"}

        # todo mensaje entrante se guarda crudo antes de procesarlo, para tener
        # trazabilidad aunque el agente o las aclaraciones fallen después.
        try:
            guardar_mensaje_raw(
                db=db,
                telefono=telefono,
                tipo=tipo,
                mensaje=contenido,
                timestamp=timestamp,
                payload=data,
                mensaje_id=mensaje_id,
            )
            db.commit()
        except IntegrityError:
            # dos copias del mismo mensaje llegaron a la vez: la otra ganó la carrera
            db.rollback()
            print(f"Mensaje duplicado ignorado (carrera): {mensaje_id}")
            return {"status": "duplicado"}
        print("MENSAJE GUARDADO")
        print(telefono, tipo, contenido)

        if tipo == "text":
            # en pagos, deudas y eventos queda el nombre (Guillén, Betty, Nana), no el número
            reportado_por = nombre_del_equipo(telefono)

            # 1. ¿Es la respuesta a una duda? ("D12 50 mil mensualidad") -- se responde por número,
            #    nunca "el siguiente mensaje de esa persona": en un grupo eso se confundiría con charla.
            respuesta_duda = detectar_respuesta_duda(contenido)
            if respuesta_duda is not None:
                id_duda, texto_respuesta = respuesta_duda
                resultado_final = resolver_duda(
                    db, id_duda, texto_respuesta, telefono=telefono, reportado_por=reportado_por
                )
                print(f"RESPUESTA A DUDA D{id_duda}: {resultado_final}")
                return _con_respuesta(resultado_final)

            # 2. ¿Hay una acción esperando confirmación (sí/no)?
            accion_pendiente = hay_accion_pendiente(db, telefono)
            if accion_pendiente is not None:
                resultado_confirmacion = procesar_respuesta_confirmacion(db, telefono, contenido)
                if resultado_confirmacion["tipo"] == "ejecutada":
                    print(f"ACCIÓN CONFIRMADA Y EJECUTADA: {resultado_confirmacion['resultado']}")
                    # un lote trae su propio mensaje (incluida la pregunta por lo dudoso)
                    return {"status": "accion_ejecutada",
                            "respuesta": resultado_confirmacion.get("mensaje_bot") or "✅ Registrado."}
                elif resultado_confirmacion["tipo"] == "rechazada":
                    print("ACCIÓN RECHAZADA POR EL USUARIO")
                    return {"status": "accion_rechazada", "respuesta": "Listo, no registré nada."}
                elif resultado_confirmacion["tipo"] == "error":
                    return {"status": "error_registro", "respuesta": resultado_confirmacion["mensaje_bot"]}
                # si es "no_es_respuesta", cae al flujo normal de abajo (no hacemos return)

            # 2b. Sin acción propia pendiente, pero escribe el admin: puede confirmar o cancelar
            #     lo que reportó otra persona (ver procesar_confirmacion_admin para las salvaguardas).
            elif es_admin(telefono):
                admin = procesar_confirmacion_admin(db, telefono, contenido)
                quien = nombre_del_equipo(telefono)
                if admin["tipo"] == "ejecutada":
                    print(f"ACCIÓN DE OTRO CONFIRMADA POR ADMIN ({quien})")
                    base = admin.get("mensaje_bot") or "✅ Registrado."
                    return {"status": "accion_ejecutada", "respuesta": f"{base} (confirmado por {quien})"}
                elif admin["tipo"] == "rechazada":
                    print(f"ACCIÓN DE OTRO CANCELADA POR ADMIN ({quien})")
                    return {"status": "accion_rechazada", "respuesta": f"Listo, no registré nada (cancelado por {quien})."}
                elif admin["tipo"] == "varias_pendientes":
                    return {"status": "varias_pendientes", "respuesta": admin["mensaje_bot"]}
                elif admin["tipo"] == "error":
                    return {"status": "error_registro", "respuesta": admin["mensaje_bot"]}

            # 2c. Anular un pago ("anular P45"): lo puede hacer un admin o quien lo reportó
            id_pago = detectar_anulacion(contenido)
            if id_pago is not None:
                resultado_final = manejar_anulacion(db, id_pago, telefono)
                print(f"ANULACIÓN: {resultado_final}")
                return _con_respuesta(resultado_final)

            # 2d. Ver un pago ("pago P85"): consulta fija, sin modelo
            numero_pago = detectar_consulta_pago(contenido)
            if numero_pago is not None:
                respuesta = describir_pago(db, numero_pago)
                print(f"DETALLE DE PAGO: {respuesta}")
                return {"status": "comando_resuelto", "comando": "pago", "respuesta": respuesta}

            # 3. Comando fijo (cierre, deudores, etc.) -- solo si no hay nada pendiente
            comando = detectar_comando(contenido)
            if comando is not None:
                respuesta = ejecutar_comando(db, comando)
                print(f"COMANDO DETECTADO: {comando} -> {respuesta}")
                return {"status": "comando_resuelto", "comando": comando.value, "respuesta": respuesta}

            # 3b. Respuesta SIN número a la pregunta que el bot acaba de hacer (ventana de 10 min).
            #     Si el agente ve que no era la respuesta, sigue como mensaje nuevo.
            duda_reciente = aclaracion_para_respuesta_implicita(db, telefono)
            if duda_reciente is not None:
                resultado_final = resolver_duda(
                    db, duda_reciente.id, contenido, telefono=telefono, reportado_por=reportado_por, implicita=True
                )
                if resultado_final is not None:
                    print(f"RESPUESTA (SIN NÚMERO) A DUDA D{duda_reciente.id}: {resultado_final}")
                    return _con_respuesta(resultado_final)

            # 4. Mensaje nuevo normal -- pasa al agente
            resultado_agente = procesar_mensaje_con_agente(db, contenido, reportado_por=reportado_por)
            resultado_final = manejar_resultado_agente(
                db, resultado_agente, telefono=telefono, contenido=contenido, reportado_por=reportado_por
            )
            print(f"MENSAJE PROCESADO: {resultado_final}")
            return _con_respuesta(resultado_final)

        # tipo distinto de "text" (imagen, audio, etc.) -- ya quedó guardado crudo,
        # el pipeline multimodal (Fase 5) todavía no lo procesa.

    except (KeyError, IndexError, TypeError, ValueError):
        db.rollback()
        return {"status": "ignored"}

    return {"status": "ok", "tipo": tipo}
