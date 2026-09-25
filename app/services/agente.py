# app/services/agente.py
import os
import json
from anthropic import Anthropic
from sqlalchemy.orm import Session

from app.services.agente_tools import TOOLS, TOOLS_ESCRITURA, ejecutar_tool
from app.services.catalogo import obtener_catalogo_para_prompt  # lo armamos abajo
from app.services.confirmaciones import guardar_accion_pendiente
from app.services.agente_tools import formatear_confirmacion
from app.services.aclaraciones import guardar_aclaracion

client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

SYSTEM_PROMPT = """<pega aquí el system prompt completo que ya diseñamos>"""


def procesar_mensaje_con_agente(db: Session, texto: str, reportado_por: str) -> dict:
    """
    Envía el mensaje al agente. Devuelve un diccionario con:
    - tipo: "accion_pendiente_confirmacion" | "consulta_resuelta" | "ambigua"
    - contenido: según el tipo (ver detalle abajo)
    """
    catalogo = obtener_catalogo_para_prompt(db)

    contexto = (
        f"Catálogo de productos/servicios:\n{catalogo['productos_servicios']}\n\n"
        f"Tipos de membresía:\n{catalogo['tipos_membresia']}\n\n"
        f"Reportado por: {reportado_por}\n\n"
        f"Mensaje: \"{texto}\""
    )

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        tools=TOOLS,
        messages=[{"role": "user", "content": contexto}],
    )

    tool_calls = [block for block in response.content if block.type == "tool_use"]
    texto_respuesta = [block.text for block in response.content if block.type == "text"]

    if not tool_calls:
        # el modelo no invocó ninguna tool -- es un caso ambiguo, responde en texto
        return {
            "tipo": "ambigua",
            "contenido": " ".join(texto_respuesta) or "No pude interpretar el mensaje.",
        }

    # Por ahora asumimos una sola tool call por mensaje (lo normal para estos casos)
    tool_call = tool_calls[0]
    nombre_tool = tool_call.name
    argumentos = tool_call.input

    if nombre_tool in TOOLS_ESCRITURA:
        # NO se ejecuta todavía -- pasa a confirmación (Tarea 4)
        return {
            "tipo": "accion_pendiente_confirmacion",
            "contenido": {
                "tool": nombre_tool,
                "argumentos": argumentos,
                "mensaje_original": texto,
                "reportado_por": reportado_por,
            },
        }
    else:
        # tools de lectura se ejecutan directo, sin riesgo
        resultado = ejecutar_tool(db, nombre_tool, argumentos, mensaje_original=texto)
        return {
            "tipo": "consulta_resuelta",
            "contenido": resultado,
        }

# app/services/agente.py (agregar)
def procesar_respuesta_aclaracion(db: Session, aclaracion, respuesta_texto: str, reportado_por: str) -> dict:
    mensaje_combinado = (
        f"Mensaje original: \"{aclaracion.mensaje_original}\"\n"
        f"Pregunta que se hizo: \"{aclaracion.pregunta_generada}\"\n"
        f"Respuesta recibida: \"{respuesta_texto}\""
    )
    resultado = procesar_mensaje_con_agente(db, mensaje_combinado, reportado_por=reportado_por)
    return resultado


def manejar_resultado_agente(db: Session, resultado_agente: dict, telefono: str,
                               contenido: str, reportado_por: str) -> dict:
    """
    Toma el resultado de procesar_mensaje_con_agente() o procesar_respuesta_aclaracion()
    y decide qué hacer según su tipo: guardar acción pendiente, guardar nueva
    aclaración, o devolver la consulta ya resuelta. Centraliza esta lógica para
    no duplicarla entre el flujo de mensaje nuevo y el flujo de respuesta a
    aclaración -- ambos terminan aquí.
    """
    if resultado_agente["tipo"] == "accion_pendiente_confirmacion":
        datos = resultado_agente["contenido"]
        guardar_accion_pendiente(
            db, telefono=telefono, tool=datos["tool"], argumentos=datos["argumentos"],
            mensaje_original=datos["mensaje_original"], reportado_por=datos["reportado_por"],
        )
        mensaje_confirmacion = formatear_confirmacion(datos["tool"], datos["argumentos"])
        return {"status": "esperando_confirmacion", "mensaje_bot": mensaje_confirmacion}

    elif resultado_agente["tipo"] == "consulta_resuelta":
        return {"status": "consulta_resuelta", "resultado": resultado_agente["contenido"]}

    else:  # ambigua -- incluye el caso de una aclaración que sigue sin resolverse
        guardar_aclaracion(
            db, telefono=telefono, mensaje_original=contenido,
            pregunta_generada=resultado_agente["contenido"], reportado_por=reportado_por,
        )
        return {"status": "ambigua_guardada", "mensaje_bot": resultado_agente["contenido"]}