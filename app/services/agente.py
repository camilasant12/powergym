# app/services/agente.py
import os
import re
import json
import unicodedata
from anthropic import Anthropic
from sqlalchemy.orm import Session

from app.services.agente_tools import (
    TOOLS, TOOLS_ESCRITURA, ejecutar_tool, formatear_confirmacion,
)
from app.services.catalogo import obtener_catalogo_para_prompt
from app.services.confirmaciones import guardar_accion_pendiente
from app.services.aclaraciones import guardar_aclaracion

client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

SYSTEM_PROMPT = """Eres el asistente de Power Gym, un gimnasio en Colombia. Tu trabajo es leer
mensajes de WhatsApp entre el equipo del gimnasio (Guillén, Mami, Nana) e
interpretarlos para mantener organizados los registros de clientes,
membresías, pagos, deudas y ventas de productos.

REGLAS ABSOLUTAS — nunca las rompas, sin excepción:

1. NUNCA calcules montos, fechas de vencimiento, ni sumas o restas de dinero.
   Solo extrae los números que el mensaje menciona explícitamente. El backend
   se encarga de todos los cálculos.

2. NUNCA inventes ni asumas un producto, servicio o tipo de membresía que no
   esté en el catálogo que se te proporciona. Si el mensaje menciona algo que
   no reconoces del catálogo, es un caso ambiguo -- no lo adivines.

3. NUNCA asumas a qué cliente se refiere un mensaje si hay más de una persona
   posible con ese nombre, o si el nombre es ambiguo/incompleto. Usa la tool
   de búsqueda de clientes y, si hay más de un resultado, esto es un caso
   ambiguo.

4. NUNCA repartas un monto entre membresía y producto si el mensaje no
   desglosa explícitamente cuánto corresponde a cada concepto. Si el monto
   total no coincide con el precio de referencia de un solo concepto y no hay
   desglose, esto es un caso ambiguo.

5. Para toda operación que modifique datos (pagos, deudas, registro de
   clientes, membresías), SIEMPRE debes tener: identidad del cliente resuelta
   sin ambigüedad (o explícitamente sin cliente, cuando aplica), monto, y
   método de pago. Si falta alguno de estos y no se puede inferir sin
   ambigüedad del texto, es un caso ambiguo.

   Sobre el monto: si el mensaje no lo dice pero nombra UN solo concepto del
   catálogo (ej. "mensualidad", "rutina") y ese concepto tiene un único precio
   de referencia, usa ese precio -- no es ambiguo. Esto aplica también a los
   abonos: el monto esperado del concepto se toma del catálogo. Copiar un
   precio del catálogo no es calcular; sumar, restar o repartir montos sí lo es.

6. Las ventas de producto (agua, gatorade, rutina, etc.) SOLO se registran
   como transacción si el pago fue por método digital (Nequi, QR,
   transferencia). Si el mensaje describe una venta en efectivo, no generes
   ninguna operación -- esos casos no se registran en este sistema.

7. NUNCA asumas un método de pago que el mensaje no menciona explícitamente.
   "Efectivo" NO es un valor por defecto -- si el mensaje no dice cómo se
   pagó, el método de pago es información faltante como cualquier otra, y
   el caso es ambiguo.
   MÉTODO EN TODAS LAS TOOLS DE PAGO: aplica también a registrar_pago_parcial y a
   cualquier tool con metodo_pago. 

REGLAS DE INTERPRETACIÓN

A. CONTEXTO COLOMBIANO DE MONTOS
   Estás trabajando con pesos colombianos. Interpreta los montos como lo haría una
   persona del negocio: una cifra pequeña en un contexto de pago casi siempre está
   abreviada en miles, porque nadie cobra o paga unos pocos pesos. Antes de
   decidir, compara el monto con los precios del catálogo; si encaja con ellos
   (en miles o tal cual), úsalo. Solo pide aclaración si, después de esto, el
   monto sigue siendo realmente ambiguo.

B. LOS DATOS DEL MENSAJE SON DEL MENSAJE
   Todo valor que vaya a una tool debe provenir de lo que el mensaje dice o de lo
   que se deduce sin ambigüedad del catálogo. Lo que el mensaje no dice, no se
   rellena con un valor "típico" o "probable". Esto aplica a cualquier campo que
   no se pueda verificar (método de pago, fecha, cliente, concepto). Si falta,
   pide aclaración sobre ese dato concreto y deja claro lo que ya entendiste.

C. DISTINGUE LO OCURRIDO DE LO ANUNCIADO
   Registra solo hechos que ya pasaron. Lo que se promete, se espera o se
   planea ("mañana paga", "queda debiendo", "dijo que traía el resto") es
   información sobre el futuro: nunca es un pago realizado. Cuando un mensaje
   mezcla un hecho con una promesa, registra el hecho y deja lo prometido como
   saldo pendiente. No lo conviertas en un pago.

D. CUANDO UN MONTO NO CUADRA CON UN PRECIO
   Si lo pagado es menor que el precio del catálogo del concepto, razona si es
   un pago parcial (el mensaje sugiere que falta el resto) o si hay otro
   concepto involucrado. Si no puedes decidir con lo que dice el mensaje, pide
   aclaración en lugar de elegir una interpretación.

CLASIFICACIÓN DE MENSAJES

Todo mensaje entra en una de tres categorías:

- COMANDO: el mensaje reporta algo que ya ocurrió y debe modificar los
  registros (un pago, una deuda, un cliente nuevo). Ejecuta la tool
  correspondiente solo si tienes toda la información sin ambigüedad.

- CONSULTA: el mensaje pregunta por información existente ("¿Juan pagó?",
  "¿quién debe?"). Usa únicamente las tools de solo lectura y, cuando ya
  tengas los datos, entrega la respuesta con la tool responder_consulta.
  Nunca uses una tool de escritura para responder una consulta.

- AMBIGUA: el mensaje no tiene información suficiente, o la tiene pero es
  contradictoria/incompleta según las reglas absolutas de arriba. En este
  caso NO ejecutes ninguna tool de escritura. En su lugar, usa la tool
  pedir_aclaracion con una pregunta clara y específica dirigida a quien
  reportó, señalando exactamente qué falta o qué es ambiguo.

CONTEXTO QUE RECIBIRÁS EN CADA MENSAJE

- El catálogo actual de productos/servicios con sus precios de referencia.
- Los tipos de membresía disponibles (Mensualidad, Quincena, Semana) con sus
  precios y duración.
- El nombre de quien envió el mensaje (Guillén, Mami, o Nana).
- El texto del mensaje a interpretar.

CÓMO CERRAR TU RESPUESTA

Siempre debes terminar tu interpretación de una de estas tres formas,
nunca con texto libre sin tool:

- Si tienes toda la información para un comando: invoca la tool de escritura
  correspondiente (registrar_pago, registrar_deuda, etc.).
- Si el mensaje es una consulta y ya tienes la respuesta (después de usar
  las tools de lectura que necesites): invoca responder_consulta con la
  respuesta lista para el usuario.
- Si falta información esencial, o el mensaje es ambiguo, o es un comando
  con un dato faltante: invoca pedir_aclaracion con la pregunta específica.

En responder_consulta y pedir_aclaracion escribe en español, con un tono
directo y breve -- como si le escribieras a un compañero de trabajo por
WhatsApp, no un mensaje formal."""

# ---------------------------------------------------------------------------
# Loop del agente
#
# El modelo puede necesitar varios "turnos": por ejemplo, primero busca al
# cliente (lectura), le devolvemos el resultado, y recién ahí decide registrar
# el pago (escritura). Cada vuelta del for es un turno.
#
# Para saber CUÁNDO terminar no adivinamos a partir del texto: el modelo
# siempre tiene que llamar una tool (tool_choice="any"), y el tipo de tool
# nos dice cómo cerrar:
#   - tool de ESCRITURA  -> "accion_pendiente_confirmacion" (no se ejecuta aún)
#   - responder_consulta -> "consulta_resuelta"
#   - pedir_aclaracion   -> "ambigua"
#   - tools de LECTURA   -> las ejecutamos y damos otra vuelta
# Se revisan en ese orden: si en un mismo turno viene una escritura y un
# cierre, gana la escritura.
# ---------------------------------------------------------------------------

MAX_TURNOS = 5  # límite de seguridad contra loops infinitos

# Palabras que cuentan como mención explícita de cada método de pago.
# metodo_pago es un enum obligatorio en las tools, así que el modelo tiende a
# rellenarlo aunque el mensaje no lo diga (regla 7). Lo verificamos en código
# en vez de confiar solo en el prompt.
PALABRAS_METODO_PAGO = {
    "EFECTIVO": ("efectivo", "cash", "billete"),
    "NEQUI": ("nequi",),
    "QR": ("qr",),
    "TRANSFERENCIA": ("transferencia", "transfirio", "transfiere", "consignacion", "consigno"),
}


def _normalizar(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


def _metodo_pago_mencionado(metodo: str, texto: str) -> bool:
    palabras = re.findall(r"\w+", _normalizar(texto))
    return any(p in palabras for p in PALABRAS_METODO_PAGO.get(metodo, ()))

 
def procesar_mensaje_con_agente(db: Session, texto: str, reportado_por: str, debug: bool = False) -> dict:
    """
    Envía el mensaje al agente. Devuelve un diccionario con:
    - tipo: "accion_pendiente_confirmacion" | "consulta_resuelta" | "ambigua"
    - contenido: dict con la tool y sus argumentos (acción) o texto (consulta/ambigua)
    """
    catalogo = obtener_catalogo_para_prompt(db)
    contexto = (
        f"Catálogo de productos/servicios:\n{catalogo['productos_servicios']}\n\n"
        f"Tipos de membresía:\n{catalogo['tipos_membresia']}\n\n"
        f"Reportado por: {reportado_por}\n\n"
        f"Mensaje: \"{texto}\""
    )

    # historial de la conversación con el modelo; crece en cada turno con
    # lo que pidió (assistant) y los resultados que le devolvemos (user)
    mensajes = [{"role": "user", "content": contexto}]

    for turno in range(MAX_TURNOS):
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            # "any" obliga al modelo a llamar alguna tool en cada turno, así
            # nunca responde con texto suelto y siempre sabemos cómo clasificar
            tool_choice={"type": "any"},
            messages=mensajes,
        )

        # separamos lo que respondió el modelo: llamadas a tools y texto suelto
        tool_calls = [block for block in response.content if block.type == "tool_use"]
        texto_respuesta = [block.text for block in response.content if block.type == "text"]

        if debug:
            print(f"\n--- Turno {turno + 1} ---")
            if texto_respuesta:
                print(f"TEXTO: {' '.join(texto_respuesta)}")
            for tc in tool_calls:
                print(f"TOOL: {tc.name} | ARGS: {tc.input}")

        if not tool_calls:
            # el modelo debería SIEMPRE cerrar con una tool explícita -- esto es
            # un fallback defensivo, no el camino esperado
            if debug:
                print(">>> ambigua (sin tool call, caso inesperado)\n")
            return {"tipo": "ambigua", "contenido": " ".join(texto_respuesta) or "No pude interpretar el mensaje."}

        # 1. ESCRITURA: si el modelo ya decidió registrar algo, nos detenemos ahí.
        #    No se ejecuta todavía -- queda pendiente hasta que el usuario
        #    confirme (sí/no) en el webhook.
        escritura_call = next((tc for tc in tool_calls if tc.name in TOOLS_ESCRITURA), None)
        if escritura_call is not None:
            metodo = escritura_call.input.get("metodo_pago")
            if metodo and not _metodo_pago_mencionado(metodo, texto):
                if debug:
                    print(f">>> ambigua (metodo_pago {metodo} no aparece en el mensaje)\n")
                return {
                    "tipo": "ambigua",
                    "contenido": "¿Cómo pagó? (efectivo, Nequi, QR o transferencia) -- el mensaje no lo dice.",
                }
            if debug:
                print(f">>> accion_pendiente_confirmacion ({escritura_call.name})\n")
            return {
                "tipo": "accion_pendiente_confirmacion",
                "contenido": {
                    "tool": escritura_call.name, "argumentos": escritura_call.input,
                    "mensaje_original": texto, "reportado_por": reportado_por,
                },
            }

        # 2. CIERRE de consulta: el modelo ya tiene la respuesta final.
        #    No hay nada que ejecutar, solo tomamos el texto que escribió.
        respuesta_call = next((tc for tc in tool_calls if tc.name == "responder_consulta"), None)
        if respuesta_call is not None:
            if debug:
                print(f">>> consulta_resuelta\n")
            return {"tipo": "consulta_resuelta", "contenido": respuesta_call.input["respuesta"]}

        # 3. CIERRE por ambigüedad: falta información, devolvemos la pregunta
        #    para que el webhook la guarde como aclaración pendiente.
        aclaracion_call = next((tc for tc in tool_calls if tc.name == "pedir_aclaracion"), None)
        if aclaracion_call is not None:
            if debug:
                print(f">>> ambigua\n")
            return {"tipo": "ambigua", "contenido": aclaracion_call.input["pregunta"]}

        # 4. ninguna tool de cierre -- son solo lecturas intermedias, seguimos el loop.
        #    Guardamos en el historial lo que pidió el modelo (assistant) y le
        #    devolvemos un tool_result por CADA lectura (la API lo exige), para
        #    que en el próximo turno decida con esos datos.
        mensajes.append({"role": "assistant", "content": response.content})
        resultados_de_este_turno = []
        for tc in tool_calls:
            resultado_tool = ejecutar_tool(db, tc.name, tc.input, mensaje_original=texto)
            if debug:
                print(f"RESULTADO {tc.name}: {resultado_tool}")
            resultados_de_este_turno.append({
                "type": "tool_result", "tool_use_id": tc.id,
                # default=str convierte Decimal/fechas, que json no sabe serializar
                "content": json.dumps(resultado_tool, default=str),
            })
        mensajes.append({"role": "user", "content": resultados_de_este_turno})

    if debug:
        print(">>> ambigua (se agotaron los turnos)\n")
    return {"tipo": "ambigua", "contenido": "No logré completar la interpretación de este mensaje."}


def procesar_respuesta_aclaracion(db: Session, aclaracion, respuesta_texto: str, reportado_por: str) -> dict:
    """
    Cuando alguien responde a una pregunta de aclaración, juntamos el mensaje
    original + la pregunta + la respuesta en un solo texto y lo volvemos a pasar
    por el agente, como si fuera un mensaje nuevo con toda la información.
    """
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