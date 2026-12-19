from datetime import datetime, timezone
import json
import re
import os

from fastapi import APIRouter, Depends, Request, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.comandos import detectar_comando, ejecutar_comando
from app.services.mensajes import guardar_mensaje_raw, mensaje_ya_procesado
from app.services.confirmaciones import (
    PALABRAS_CONFIRMACION, acciones_de_la_cita, acciones_pendientes, expirar_vencidas, minutos_vigencia,
    procesar_respuesta_confirmacion, procesar_confirmacion_admin, rechazar_con_correccion,
)
from app.services.agente import manejar_resultado_agente, procesar_mensaje_con_agente, resolver_duda
from app.services.transferencias import (
    aplicar_transferencia, candidatas, consumir_las_nombradas, contexto_de_transferencias, nota_de_transferencia,
    pegar_nota,
)
from app.services.aclaraciones import (
    aclaraciones_para_respuesta_implicita, detectar_respuesta_duda, dudas_de_la_cita, filtro_de_charla_activo,
    omitir_productos_activo, quitar_productos,
    parece_reporte_o_consulta, parece_respuesta, es_cierre_manual, cerrar_ultima_duda_de, es_acuse,
)
from app.services import gym
from app.services.anulaciones import (
    ayuda_anular, detectar_anulacion, detectar_anulacion_por_nombre, manejar_anulacion,
)
from app.services.detalle_pago import detectar_consulta_pago, describir_pago
from app.services.whatsapp import (
    es_admin, nombre_del_equipo, numero_autorizado, obtener_numeros_autorizados,
)

router = APIRouter(
    prefix="/webhook",
    tags=["WhatsApp"],
)

VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN")


_SI_SOLO = re.compile(r"^[\s¡!.,]*(?P<palabra>[a-záéíóú]+)[\s¡!.,]*$", re.IGNORECASE)


def _nombre_de_operacion(db, args: dict) -> str | None:
    """Nombre del cliente de una operación propuesta (el escrito, o el del cliente ya encontrado)."""
    if args.get("cliente_nombre"):
        return args["cliente_nombre"]
    try:
        return gym.nombre_cliente(db, args["cliente_id"]) if args.get("cliente_id") else None
    except Exception:
        return None


def _separar_confirmacion(texto: str) -> tuple[str, str] | None:
    """
    «Si\nY Juan David es un cliente nuevo»: una primera línea que es solo un sí, y más texto debajo.
    Devuelve ("sí", "<el resto>") o None. Un «ok, entendido» o un sí con texto en la misma línea NO cuenta.
    """
    primera, _, resto = texto.partition("\n")
    m = _SI_SOLO.match(primera)
    if not m or not resto.strip() or m.group("palabra").lower() not in PALABRAS_CONFIRMACION:
        return None
    return "sí", resto.strip()


def _unir_previo(previo: str | None, resultado: dict) -> dict:
    """Si el mensaje traía un sí + otra cosa, primero va lo que respondió el sí y después la respuesta a lo demás."""
    if not previo:
        return resultado
    resultado = resultado if "respuesta" in resultado else _con_respuesta(resultado)
    extras = [t for t in [resultado.get("respuesta"), *(resultado.get("respuesta_extra") or [])] if t]
    return {**resultado, "respuesta": previo, "respuesta_extra": extras, "reaccion": None}


MENSAJE_AUDIO = "Si este audio reporta algo, escríbelo. No entiendo audios."
MENSAJE_IMAGEN = ("No entiendo imágenes. Si es un comprobante, escribe quién pagó, cuánto, el concepto y "
                  "el método (ej: «Ana Ruiz pagó 50 mil mensualidad Nequi»). La imagen queda guardada "
                  "para verificarla en el reporte del día.")


def _con_respuesta(resultado: dict) -> dict:
    """Agrega 'respuesta': el texto que el bot debe escribir en el chat (None = no decir nada).
    El gateway de WhatsApp lee solo este campo."""
    texto = resultado.get("mensaje_bot")
    if texto is None and resultado.get("status") == "consulta_resuelta":
        contenido = resultado.get("resultado")
        texto = contenido if isinstance(contenido, str) else None
    # sin texto que escribir, el bot reacciona al mensaje: ✅ se registró, ❓ quedó una duda
    reaccion = None
    if texto is None:
        reaccion = {"accion_ejecutada": "✅", "ambigua_guardada": "❓"}.get(resultado.get("status"))
    extra = [t for t in (resultado.get("mensajes_extra") or []) if t]
    return {**resultado, "respuesta": texto, "reaccion": reaccion, **({"respuesta_extra": extra} if extra else {})}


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
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="El cuerpo no es un JSON válido")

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
            # si respondió citando un mensaje de WhatsApp, el texto de ese mensaje
            citado = (mensaje_whatsapp.get("context") or {}).get("text")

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
            vencidas = expirar_vencidas(db, telefono)
            pendientes = acciones_pendientes(db, telefono)
            accion_pendiente = pendientes[-1] if pendientes else None
            if (accion_pendiente is None and vencidas
                    and contenido.strip().lower() in PALABRAS_CONFIRMACION):
                # un «sí» tardío no registra nada: se avisa para que lo reporten de nuevo
                return {"status": "accion_vencida", "respuesta": (
                    f"⏰ Esa propuesta venció (más de {minutos_vigencia()} min sin respuesta) y no registré nada. "
                    "Si era un pago real, repórtalo de nuevo.")}
            previo = None
            if accion_pendiente is not None:
                separado = _separar_confirmacion(contenido)
                if separado is not None:
                    # «Si» en la primera línea y más texto debajo: se confirma y el resto se procesa como mensaje nuevo
                    citadas_si = acciones_de_la_cita(db, telefono, citado)
                    r = procesar_respuesta_confirmacion(db, telefono, separado[0], acciones=citadas_si or None)
                    previo = (r.get("mensaje_bot") or "✅ Registrado.") if r["tipo"] in ("ejecutada", "error") else None
                    print(f"CONFIRMADA CON TEXTO ADICIONAL: {r['tipo']}")
                    contenido = separado[1]
                    accion_pendiente = None
            if accion_pendiente is not None:
                # «No, <corrección>»: se cancela la propuesta y se reinterpreta con la corrección
                citadas = acciones_de_la_cita(db, telefono, citado)
                correccion = rechazar_con_correccion(db, telefono, contenido,
                                                     accion=citadas[-1] if citadas else accion_pendiente)
                if correccion is not None:
                    print("PROPUESTA RECHAZADA CON CORRECCIÓN")
                    resultado_agente = procesar_mensaje_con_agente(db, correccion, reportado_por=reportado_por)
                    resultado_final = manejar_resultado_agente(
                        db, resultado_agente, telefono=telefono, contenido=correccion, reportado_por=reportado_por
                    )
                    return _con_respuesta(resultado_final)
                # sin cita, el sí/no vale para todas las propuestas pendientes; citando una, solo para esa
                resultado_confirmacion = procesar_respuesta_confirmacion(
                    db, telefono, contenido, acciones=citadas or None)
                if resultado_confirmacion["tipo"] == "ejecutada":
                    print(f"ACCIÓN CONFIRMADA Y EJECUTADA: {resultado_confirmacion['resultado']}")
                    # un lote trae su propio mensaje (incluida la pregunta por lo dudoso)
                    if resultado_confirmacion.get("fallidas") and not resultado_confirmacion.get("registradas"):
                        return {"status": "error_registro", "respuesta": resultado_confirmacion["mensaje_bot"]}
                    return {"status": "accion_ejecutada",
                            "respuesta": resultado_confirmacion.get("mensaje_bot") or "✅ Registrado."}
                elif resultado_confirmacion["tipo"] == "rechazada":
                    print("ACCIÓN RECHAZADA POR EL USUARIO")
                    duda_id = resultado_confirmacion.get("duda_id")
                    return {"status": "accion_rechazada", "respuesta": "Listo, no registré nada."
                            + (f" D{duda_id} sigue pendiente." if duda_id else "")}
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
                return _unir_previo(previo, _con_respuesta(resultado_final))

            # 2c2. "Anular pago <nombre>" sin número: se muestran los pagos de esa persona con su número
            nombre_anular = detectar_anulacion_por_nombre(contenido)
            if nombre_anular is not None:
                resultado_final = ayuda_anular(db, nombre_anular)
                print(f"AYUDA PARA ANULAR: {resultado_final}")
                return _unir_previo(previo, _con_respuesta(resultado_final))

            # 2d. Ver un pago ("pago P85"): consulta fija, sin modelo
            numero_pago = detectar_consulta_pago(contenido)
            if numero_pago is not None:
                respuesta = describir_pago(db, numero_pago)
                print(f"DETALLE DE PAGO: {respuesta}")
                return _unir_previo(previo, {"status": "comando_resuelto", "comando": "pago", "respuesta": respuesta})

            # 3. Comando fijo (cierre, deudores, etc.) -- solo si no hay nada pendiente
            comando = detectar_comando(contenido)
            if comando is not None:
                respuesta = ejecutar_comando(db, comando, contenido)
                print(f"COMANDO DETECTADO: {comando} -> {respuesta}")
                return _unir_previo(previo, {"status": "comando_resuelto", "comando": comando.value, "respuesta": respuesta})

            # 3a. Respondió CITANDO un mensaje en WhatsApp: si el citado es la pregunta del bot (o el reporte
            #     del que salieron dudas), la respuesta es para esas dudas, aunque haya varias abiertas.
            dudas_citadas = dudas_de_la_cita(db, citado)
            if dudas_citadas:
                resultado_final = resolver_duda(
                    db, dudas_citadas[0].id, contenido, telefono=telefono, reportado_por=reportado_por,
                    implicita=True, otras=dudas_citadas[1:], reescribir_pregunta=len(dudas_citadas) == 1,
                )
                if resultado_final is not None:
                    print(f"RESPUESTA CITANDO LAS DUDAS {[a.id for a in dudas_citadas]}: {resultado_final}")
                    return _unir_previo(previo, _con_respuesta(resultado_final))

            # 3b. Respuesta SIN número ni cita a la pregunta que el bot acaba de hacer (ventana de 10 min).
            #     Solo si el mensaje PARECE una respuesta (corto, sin contar un pago): un reporte nuevo que llega
            #     seguido no es la respuesta a la duda anterior. Si el agente ve que no era, sigue como mensaje nuevo.
            if parece_respuesta(contenido):
                dudas_recientes = aclaraciones_para_respuesta_implicita(db, telefono)
                if dudas_recientes:
                    resultado_final = resolver_duda(
                        db, dudas_recientes[0].id, contenido, telefono=telefono, reportado_por=reportado_por,
                        implicita=True, otras=dudas_recientes[1:], reescribir_pregunta=False,
                    )
                    if resultado_final is not None:
                        print(f"RESPUESTA (SIN NÚMERO) A LAS DUDAS {[a.id for a in dudas_recientes]}: {resultado_final}")
                        return _unir_previo(previo, _con_respuesta(resultado_final))

            # 3b2. «Descartar» a secas (sin D<n>, sin cita y fuera de la ventana): cierra la última duda abierta de esta
            #      persona y avisa cuáles le siguen abiertas. Si no tiene ninguna, sigue como mensaje normal.
            if es_cierre_manual(contenido):
                cerrada, siguen = cerrar_ultima_duda_de(db, telefono)
                if cerrada is not None:
                    aviso = f"✅ D{cerrada.id} cerrada, no registré nada."
                    if siguen:
                        aviso += (" Siguen abiertas: " + ", ".join(f"D{a.id}" for a in siguen)
                                  + ". Para cerrarlas: D<número> descartar")
                    print(f"DUDA CERRADA A MANO (SIN NÚMERO): D{cerrada.id}")
                    return _unir_previo(previo, _con_respuesta({"status": "duda_cerrada", "mensaje_bot": aviso}))

            # 3b3. Un «Sí» / «ok» / «👍» suelto que llegó hasta aquí no confirma ni responde nada (las propuestas y las
            #      dudas ya lo tomaron antes): es el acuse de un aviso, por ejemplo de una transferencia. Silencio.
            if es_acuse(contenido):
                print(f"ACUSE IGNORADO: {contenido[:30]!r}")
                return _unir_previo(previo, {"status": "ignorado", "motivo": "acuse", "respuesta": None, "reaccion": None})

            # 3c0. Productos (agua, gatorade, proteínas…): no se registran ni se preguntan. Se quitan las líneas que
            #      solo hablan de eso; si no queda nada, el bot calla. Cero tokens: se decide antes del modelo.
            quito_productos = False
            if omitir_productos_activo():
                try:
                    cat_p = gym.catalogo(db)
                    nombres_producto = [x["nombre"] for x in cat_p["productos"] if x.get("tipo") == "PRODUCTO"]
                    nombres_plan = [x["nombre"] for x in cat_p.get("membresias", [])]
                except Exception:          # sin catálogo se usa solo la lista fija
                    nombres_producto, nombres_plan = [], []
                sin_productos = quitar_productos(contenido, nombres_producto, nombres_plan)
                if sin_productos != contenido:
                    quito_productos = True
                    print(f"PRODUCTOS OMITIDOS: {contenido[:80]!r}")
                    if not sin_productos:
                        return _unir_previo(previo, {"status": "ignorado", "motivo": "producto", "respuesta": None, "reaccion": None})
                    contenido = sin_productos

            # 3c. Charla del equipo: sin cifras, verbos de pago, conceptos del catálogo ni preguntas no hay nada
            #     que registrar ni consultar. No se pasa al modelo y el bot calla (el mensaje ya quedó guardado).
            # (si se recortó un producto, lo que queda ya trae un plan, la rutina o un monto: no es charla)
            if filtro_de_charla_activo() and not quito_productos:
                try:
                    cat = gym.catalogo(db)
                    conceptos = [x["nombre"] for x in (cat["productos"] + cat["membresias"])]
                except Exception:          # sin catálogo no se filtra: mejor preguntar de más que perder un pago
                    conceptos = None
                # un nombre suelto de cliente («Sharith Sáenz») no es charla: es un reporte incompleto y se pregunta
                try:
                    es_nombre = len(contenido.split()) <= 5 and bool(gym.buscar_cliente(db, contenido))
                except Exception:
                    es_nombre = True
                if (conceptos is not None and not es_nombre
                        and not parece_reporte_o_consulta(contenido, conceptos)):
                    print(f"CHARLA IGNORADA (sin señales de reporte): {contenido[:60]!r}")
                    return _unir_previo(previo, {"status": "ignorado", "motivo": "charla", "respuesta": None, "reaccion": None})

            # 4. Mensaje nuevo normal -- pasa al agente
            # Si acaba de avisarse una transferencia (o cita el aviso), el modelo sabe quién pagó cuando la respuesta
            # no trae nombre («cliente nuevo, mensualidad por qr»). Solo se agrega la nota dentro de esa ventana.
            cands = candidatas(cita=citado)
            nota = contexto_de_transferencias(cita=citado)
            extra = {"contexto_extra": nota} if nota else {}
            resultado_agente = procesar_mensaje_con_agente(db, contenido, reportado_por=reportado_por, **extra)
            # Si la operación es de quien acaba de transferir y no dijeron «efectivo», se registra por TRANSFERENCIA
            coincidencia = None
            if cands and resultado_agente.get("tipo") in ("accion_pendiente_confirmacion", "lote_pendiente_confirmacion"):
                coincidencia = aplicar_transferencia(
                    resultado_agente["contenido"], resultado_agente["tipo"], contenido, cands,
                    lambda args: _nombre_de_operacion(db, args))
            resultado_final = manejar_resultado_agente(
                db, resultado_agente, telefono=telefono, contenido=contenido, reportado_por=reportado_por
            )
            if resultado_final.get("status") == "esperando_confirmacion":
                aviso = nota_de_transferencia(coincidencia, quito_productos) if coincidencia else None
                if aviso:   # misma frase de siempre, con la cláusula dentro; no es un mensaje nuevo
                    resultado_final["mensaje_bot"] = pegar_nota(
                        resultado_final.get("mensaje_bot") or "", aviso, coincidencia["indice"],
                        resultado_agente["tipo"] == "lote_pendiente_confirmacion")
                if nota:
                    consumir_las_nombradas(resultado_final.get("mensaje_bot") or "")   # esa transferencia ya se atendió
            print(f"MENSAJE PROCESADO: {resultado_final}")
            return _unir_previo(previo, _con_respuesta(resultado_final))

        if tipo == "audio":
            # no entendemos audios (Fase 5): ya quedó guardado y el bot avisa en el grupo para que
            # lo escriban; el reporte del día cuenta los audios.
            return {"status": "audio_sin_procesar", "reaccion": None, "respuesta": MENSAJE_AUDIO}

        if tipo == "image":
            # una foto puede ser el comprobante de un pago: no la leemos (Fase 5), pero queda guardada,
            # el bot pide que se escriba y el reporte del día la cuenta para verificarla a mano.
            return {"status": "imagen_sin_procesar", "reaccion": None, "respuesta": MENSAJE_IMAGEN}

        # otros tipos (video, sticker, etc.) -- ya quedó guardado crudo, el pipeline multimodal todavía no lo procesa.

    except (KeyError, IndexError, TypeError, ValueError):
        db.rollback()
        return {"status": "ignored"}

    return {"status": "ok", "tipo": tipo}
