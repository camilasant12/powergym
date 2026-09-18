# app/services/agente.py
import os
import json
from anthropic import Anthropic
from sqlalchemy.orm import Session

from app.services.agente_tools import TOOLS, TOOLS_ESCRITURA, ejecutar_tool
from app.services.catalogo import obtener_catalogo_para_prompt  # lo armamos abajo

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