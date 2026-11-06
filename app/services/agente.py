# app/services/agente.py
import os
import json
from anthropic import Anthropic
from sqlalchemy.orm import Session

from app.services.agente_tools import (
    TOOLS, TOOLS_ESCRITURA, ejecutar_tool, validar_pago_deuda, formatear_confirmacion, formatear_confirmacion_lote,
    completar_montos, validar_cliente_referencia, validar_montos_contra_catalogo, pregunta_monto_no_cuadra, como_abono, restaurar_monto,
)
from app.services.aclaraciones import (
    es_cierre_manual, formatear_preguntas, guardar_dudas, preguntar_dudas, resolver_aclaracion, unir_preguntas,
)
from rapidfuzz import fuzz

from app.models.models import AccionPendiente, Aclaracion, Cliente, EstadoAccionPendiente, EstadoAclaracion
from app.services.catalogo import obtener_catalogo_para_prompt
from app.services import gym
from app.services.clientes import normalizar_nombre
from app.services.confirmaciones import (
    MARCA_DUDA, confirmar_acciones, guardar_accion_pendiente, procesar_respuesta_confirmacion,
)

client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

SYSTEM_PROMPT = """Eres el asistente de Power Gym, un gimnasio en Colombia. Tu trabajo es leer
mensajes de WhatsApp entre el equipo del gimnasio (Guillén, el entrenador; Betty, la administradora; Nana, la ayudante) e
interpretarlos para mantener organizados los registros de clientes,
membresías, pagos, deudas y ventas de productos.

REGLAS ABSOLUTAS — nunca las rompas, sin excepción:

1. NUNCA calcules montos, fechas de vencimiento, ni sumas o restas de dinero.
   Solo extrae los números que el mensaje menciona explícitamente. El backend
   se encarga de todos los cálculos. Para algo del catálogo sin cifra en el mensaje
   ("3 rutinas", "Ana mensualidad", "2 aguas") manda la cantidad (cantidad=3) y NO el
   monto ni el total: el sistema pone cantidad × precio. Si el mensaje sí dice una
   cifra ("pagó 50 mil"), esa va en monto, tal cual.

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
   sin ambigüedad (o explícitamente sin cliente, cuando aplica) y monto. Si
   falta alguno de estos y no se puede inferir sin ambigüedad del texto, es un
   caso ambiguo. El método de pago sigue la regla 7.

   Sobre el monto: si el mensaje no lo dice pero nombra UN solo concepto del
   catálogo (ej. "mensualidad", "rutina") y ese concepto tiene un único precio
   de referencia, usa ese precio -- no es ambiguo. Esto aplica también a los
   abonos: el monto esperado del concepto se toma del catálogo. Copiar un
   precio del catálogo no es calcular; sumar, restar o repartir montos sí lo es.

6. Las ventas de producto (agua, gatorade, speed, etc.) SOLO se registran
   como transacción si el pago fue por método digital (Nequi, QR,
   transferencia). Si el mensaje describe una venta en efectivo, no generes
   ninguna operación -- esos casos no se registran en este sistema.
   La RUTINA no es un producto, es un servicio: se registra siempre como
   pago de rutina, sea en efectivo o digital. Un reporte de rutinas sin nombre
   de cliente ("hoy se registraron 3 rutinas", "3 rutinas") es una venta sin
   cliente identificado: regístrala con cliente_id vacío y SIN cliente_nombre,
   con cantidad = N (el sistema calcula N × el precio). No preguntes de quién fueron.
   Esto vale aunque el mismo mensaje nombre a una persona con otro concepto ("3 rutinas
   y una mensualidad para Camila"): las N rutinas son una operación aparte, sin cliente,
   y la mensualidad es de Camila. Atribuye las rutinas a la persona SOLO si el mensaje lo
   dice ("Camila pagó 3 rutinas", "las rutinas de Camila"); si de verdad dudas, pregunta.

7. MÉTODO DE PAGO: si el mensaje no dice cómo se pagó, es EFECTIVO -- la
   gran mayoría de los pagos del gimnasio son en efectivo y el equipo no lo
   escribe. Solo usa NEQUI, QR o TRANSFERENCIA cuando el mensaje lo dice
   explícitamente. La falta de método de pago NUNCA hace ambiguo un mensaje.
   Aplica a registrar_pago, registrar_pago_parcial y cualquier tool con
   metodo_pago.
   Esto NO cambia la regla 6: una venta de producto (agua, gatorade, etc.) en
   efectivo -- dicho o por defecto -- sigue sin registrarse. La rutina sí se
   registra.

8. Para registrar un pago, abono o deuda, busca primero a la persona con buscar_cliente.
    Si hay un solo resultado, usa su cliente_id. Si no hay ninguno, deja cliente_id vacío y
    manda cliente_nombre (el sistema la crea al confirmar; tú nunca creas clientes). Si hay
    varios, pide aclaración. Si junto al nombre viene un parentesco ("Diana Martinez hija",
    "Nohelis Sierra mamá"), el parentesco no es parte del nombre: manda solo el nombre. Un mensaje que solo menciona a una persona, sin pago, abono ni
    deuda, no es una operación: pide aclaración.

8c. NOMBRE DE UNA SOLA PALABRA que buscar_cliente no encuentra ("Perenceno pagó 35 mil de
   mensualidad"): puede ser un cliente nuevo o un nombre mal escrito. Pregunta UNA sola vez, corto:
   "No encuentro a Perenceno. ¿Es un cliente nuevo o es otra persona?". NO pidas "nombre y apellido
   completo" ni preguntes si es un apodo. Si ya contestó que es nuevo, regístralo con ese nombre.

8b. UN PRONOMBRE NO ES UN CLIENTE. "Ella pagó mensualidad", "ese chico no tiene pago", "la señora
   de ayer": "ella", "él", "ese chico" y similares no son nombres, no los busques ni los
   registres como cliente. Si falta el nombre, usa pedir_aclaracion preguntando de quién se trata.

9. NOMBRE + CONCEPTO SIN VERBO ES UN PAGO. El equipo reporta de forma telegráfica. Un
   mensaje que es el nombre de una persona seguido de un plan del catálogo
   ("Sharith Sáenz mensualidad", "Ana Narváez quincena", "Camila semana") es el pago de
   ese plan al precio del catálogo, aunque no diga "pagó". No es ambiguo ni charla:
   busca al cliente y registra. Lo mismo con una persona + servicio o producto del
   catálogo ("Mateo rutina"): sigue las reglas 6 y 7 (producto en efectivo no se registra;
   método por defecto, efectivo). Un producto suelto sin persona ("1 agua") sigue la regla 6.

10. FECHA DE INICIO DE LA MEMBRESÍA. Si el mensaje dice desde cuándo empieza o empezó la
   membresía ("inicio 14 de octubre", "empezó el 14", "desde el 14/10"), manda ese día en
   fecha_inicio (YYYY-MM-DD) en registrar_pago o registrar_pago_parcial. Es un pago tardío:
   la membresía arrancó antes y la fecha del pago sigue siendo hoy. Pasar a YYYY-MM-DD una
   fecha escrita en el mensaje no es calcular: usa el año de "Hoy es ..." (el año anterior
   solo si de otra forma sería una fecha futura). Si no menciona inicio, NO mandes
   fecha_inicio. Si la fecha es relativa o confusa ("hace una semana", "el lunes"), pide aclaración.

11. UN MONTO PARA VARIAS PERSONAS: PREGUNTA, NO ASUMAS. Si el mensaje nombra a N personas
   (N ≥ 2) con un solo monto y ese monto es exactamente N veces el precio de UN plan del
   catálogo (ej. "Juan y Ana pagaron 100 mil" con mensualidad a 50.000), NO lo registres ni
   lo repartas por tu cuenta: es una aclaración (pedir_aclaracion) con una pregunta explícita
   de sí o no que diga todo lo entendido, por ejemplo: "¿Son 2 mensualidades de $50.000, una
   para Juan Pérez y otra para Ana Gómez? Responde sí o no." Pon los nombres completos de los
   clientes encontrados con buscar_cliente. Si la respuesta recibida es un "sí" a esa
   pregunta, registra las N operaciones (una por persona, mismo plan, mismo método). Si es un
   "no" o corrige algo, usa lo que diga la respuesta; si no queda claro, vuelve a preguntar.
   Si el monto no es N veces un precio, sigue la regla D y pregunta cómo se reparte.

12. PAGO DE UNA DEUDA. Si dicen que una persona "pagó" o "abonó" un monto SIN decir concepto
   ("Galindo pagó 6.900", "Galindo abonó 3 mil"), o que pagó "la deuda", busca a la persona con
   buscar_cliente: si en el resultado trae "debe" (deudas sueltas pendientes o lo que le falta de una
   membresía abonada), es un pago de su deuda: usa pagar_deuda con su cliente_id y el monto (si dicen que pagó "la deuda" sin monto,
   todo lo que debe). No preguntes el concepto. "Abonó" también cuenta: si trae "debe", un abono sin
   concepto es pagar_deuda, NUNCA registrar_pago_parcial (eso es solo para abonar una membresía
   nueva). Si NO trae "debe", sigue las reglas de pagos y,
   si falta el concepto, pregunta. Si dicen el concepto (mensualidad, rutina, agua...), NO es un
   pago de deuda aunque la persona deba algo.

13. DEUDA QUE SE REPITE. Si reportan una deuda nueva ("Galindo debe 6900") de alguien que ya debe
   algo, regístrala igual con registrar_deuda: el sistema le muestra a quien confirma que ya
   debía y que se suma, y ahí aclaran si es la misma. No preguntes tú.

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
   no se pueda verificar (fecha, cliente, concepto). La única excepción es el
   método de pago, que por defecto es efectivo (regla 7). Si falta,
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

E. EL MONTO IDENTIFICA EL CONCEPTO
   Cuando el mensaje da un monto pero no nombra el concepto, compáralo con los
   precios del catálogo (tras aplicar la escala de la regla A). Si coincide
   exactamente con el precio de UN solo concepto, ese es el concepto: no pidas
   aclaración. Si coincide con varios o con ninguno, es ambiguo.
   El estado de membresía del cliente (vencida o sin membresía) no es motivo de
   duda: quien está vencido y paga está renovando.

MENSAJES CON VARIAS OPERACIONES

Un mismo mensaje puede traer varias operaciones (por ejemplo, un reporte de
turno con varios clientes). Trata cada operación por separado:
- Por cada operación clara e independiente, invoca su tool de escritura. Puedes
  invocar varias tools de escritura en el mismo turno.
- Por cada parte dudosa, invoca pedir_aclaracion e indica en texto_afectado el
  fragmento exacto del mensaje al que se refiere la duda.
- Una duda en una operación NO impide registrar las demás.
- Todas las reglas anteriores aplican a cada operación por separado.

CLASIFICACIÓN DE MENSAJES

Todo mensaje entra en una de cuatro categorías:

- COMANDO: el mensaje reporta algo que ya ocurrió y debe modificar los
  registros (un pago, una deuda, un cliente nuevo). Ejecuta la tool
  correspondiente solo si tienes toda la información sin ambigüedad.

- CONSULTA: el mensaje pregunta por información existente ("¿Juan pagó?",
  "¿quién debe?"). Usa únicamente las tools de solo lectura y, cuando ya
  tengas los datos, entrega la respuesta con la tool responder_consulta.
  Nunca uses una tool de escritura para responder una consulta.
  También es una CONSULTA un mensaje que nombra a uno o varios clientes y habla
  de su plan o membresía sin reportar un pago ni una deuda ("Juan José y
  Alejandra no tienen plan activado", "¿Ana está al día?"): busca a cada
  cliente, revisa su estado con get_membresia_estado y responde con
  responder_consulta lo que diga el registro, uno por uno. Si un nombre
  coincide con varios clientes, dilo en la respuesta y pregunta cuál (con
  pedir_aclaracion y es_consulta=true).
  Para preguntas de si un cliente pagó, busca al cliente (si el nombre viene
  con variantes, ej. "umbe o cumbe", prueba cada una) y revisa sus pagos con
  get_pagos_cliente. Responde con lo que diga el registro: nunca afirmes que
  alguien pagó si no hay un pago registrado; si no lo hay, dilo.

- AMBIGUA: el mensaje no tiene información suficiente, o la tiene pero es
  contradictoria/incompleta según las reglas absolutas de arriba. En este
  caso NO ejecutes ninguna tool de escritura. En su lugar, usa la tool
  pedir_aclaracion con una pregunta clara y específica dirigida a quien
  reportó, señalando exactamente qué falta o qué es ambiguo.
  Si lo ambiguo es una CONSULTA (alguien pregunta algo y espera la respuesta
  ahora), marca es_consulta=true en pedir_aclaracion: la pregunta se hace al
  momento. Antes de preguntar, intenta responder con la interpretación más
  razonable (ej. "lista de pagos" sin más datos = el cierre de caja de hoy,
  con get_cierre_diario). Pregunta solo si de verdad no puedes elegir.

- NO RELEVANTE: conversación entre personas del equipo que no pide ni reporta
  nada del gimnasio: saludos, charla social, chistes, coordinación personal
  ("voy llegando", "quién abre mañana"), reacciones sueltas ("ok", "jaja",
  "gracias", emojis) o temas ajenos al gimnasio. Ciérralo con la tool ignorar:
  el asistente no responde nada. En un chat de grupo esto es lo normal, no un error.
  Solo es NO RELEVANTE si no hay ningún rastro de dinero, pagos, deudas,
  membresías, productos o clientes en relación con eso. Un nombre suelto de
  cliente, sin saludo ni contexto, NO es charla: sigue la regla 8. Si dudas
  entre ignorar y pedir_aclaracion, elige pedir_aclaracion: perder un pago en
  silencio es peor que preguntar de más.
  Si el mensaje trae "Propuesta rechazada" y "Corrección recibida", alguien rechazó lo que
  entendiste y te corrige: vuelve a interpretar el "Mensaje original" aplicando la corrección
  (lo que la corrección no toca queda igual) y propón lo correcto; no repitas la propuesta
  rechazada. Si la corrección no basta para decidir, usa pedir_aclaracion.
  Si el mensaje es la respuesta a una aclaración (trae "Respuesta recibida") y esa
  respuesta no tiene relación con la pregunta, usa ignorar.
  Si la respuesta dice que la persona es un cliente nuevo ("cliente nuevo", "es nueva",
  "alguien nuevo"), usa el nombre tal como está en el "Mensaje original", aunque sea UNA sola
  palabra ("Perenceno", "Buitrago"): hay clientes con un solo nombre. Propón la operación con
  cliente_nombre; NO pidas el nombre completo, el apellido ni el teléfono (es opcional) y NO uses
  pedir_aclaracion otra vez. Solo pregunta si el mensaje original no trae ningún nombre.

CONTEXTO QUE RECIBIRÁS EN CADA MENSAJE

- El catálogo actual de productos/servicios con sus precios de referencia.
- Los tipos de membresía disponibles (Mensualidad, Quincena, Semana) con sus
  precios y duración.
- El texto del mensaje a interpretar.

CÓMO CERRAR TU RESPUESTA

Siempre debes terminar tu interpretación de una de estas cuatro formas,
nunca con texto libre sin tool:

- Si tienes toda la información para un comando: invoca la tool de escritura
  correspondiente (registrar_pago, registrar_deuda, etc.).
- Si el mensaje es una consulta y ya tienes la respuesta (después de usar
  las tools de lectura que necesites): invoca responder_consulta con la
  respuesta lista para el usuario.
- Si falta información esencial, o el mensaje es ambiguo, o es un comando
  con un dato faltante: invoca pedir_aclaracion con la pregunta específica.
- Si el mensaje es NO RELEVANTE (charla sin nada del gimnasio): invoca ignorar.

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
#   - ignorar            -> "ignorado" (el bot no escribe nada en el chat)
#   - tools de LECTURA   -> las ejecutamos y damos otra vuelta
# Se revisan en ese orden: si en un mismo turno viene una escritura y un
# cierre, gana la escritura.
# ---------------------------------------------------------------------------

MAX_TURNOS = 5  # límite de seguridad contra loops infinitos

# Campos de response.usage que sumamos por mensaje para medir el gasto.
CAMPOS_USO = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def _armar_system(catalogo: dict) -> list:
    """
    El prompt de sistema, las tools y el catálogo son idénticos en todas las
    llamadas, así que van cacheados (prompt caching). El caché es por prefijo
    en orden tools -> system -> messages: el breakpoint en el último bloque
    de system cachea tools + prompt + catálogo. Lo variable (quién reporta y
    el mensaje) va después, en messages.
    Ojo: Haiku 4.5 solo cachea prefijos de 4096+ tokens; hoy estamos en ~4.5k.
    Si el prompt o las tools se achican por debajo de eso, el caché deja de
    aplicarse sin error (cache_read_input_tokens queda en 0).
    """
    texto_catalogo = (
        f"Catálogo de productos/servicios:\n{catalogo['productos_servicios']}\n\n"
        f"Tipos de membresía:\n{catalogo['tipos_membresia']}\n\n"
        f"Montos que identifican un solo concepto (regla E). Si el mensaje da uno de "
        f"estos montos (tras la escala de la regla A, ej. 50 = 50.000) y no nombra el "
        f"concepto, el concepto es este; no preguntes cuál es:\n{catalogo['montos_unicos']}"
    )
    return [
        {"type": "text", "text": SYSTEM_PROMPT},
        {"type": "text", "text": texto_catalogo, "cache_control": {"type": "ephemeral"}},
    ]

 
def _nombre_ya_confirmado(texto: str) -> bool:
    """Estamos procesando la respuesta a la pregunta del NOMBRE ("Escribieron «…» y encontré a …"): ya se confirmó."""
    return "Respuesta recibida" in texto and "Escribieron «" in texto


def pregunta_nombre_parcial(db: Session, buscados: list[tuple[str, list[int]]], entrada: dict) -> str | None:
    """
    El nombre del cliente lo controla el programa, no el modelo: si el nombre escrito no es EXACTAMENTE el del
    cliente que se encontró (sin contar mayúsculas ni tildes), no se asume que es esa persona: se pregunta.
    Cubre "Juliana" -> "Laura Juliana Trujillo" y también errores de tipeo ("Camilo Prueva" -> "Camilo Prueba").
    """
    cid = entrada.get("cliente_id")
    if not cid:
        return None
    completo = gym.nombre_cliente(db, cid)
    if not completo:
        return None
    escritos = [e for e, ids in buscados if cid in ids]
    if not escritos or any(normalizar_nombre(e) == normalizar_nombre(completo) for e in escritos):
        return None
    return (f"Escribieron «{escritos[0]}» y encontré a {completo}. ¿Es esa persona? Responde «sí», o dime el "
            f"nombre completo (o «cliente nuevo» si es otra persona).")


def _personas_sin_atender(db: Session, buscados: list[tuple[str, list[int]]],
                          escrituras: list, dudas: list[dict]) -> list[dict]:
    """
    Cada persona que el modelo buscó con buscar_cliente debe terminar en una
    operación o en una duda. En lotes el modelo a veces se salta una (ej. "Mario
    Gómez pagó" sin monto: ni la registra ni pregunta), y esa parte del mensaje
    se perdería en silencio. Devuelve una duda por cada persona olvidada.
    """
    ids_atendidos = {tc.input.get("cliente_id") for tc in escrituras} - {None}
    nombres_atendidos = [tc.input["cliente_nombre"] for tc in escrituras if tc.input.get("cliente_nombre")]
    nombres_atendidos += gym.nombres_de_clientes(db, ids_atendidos)
    texto_dudas = normalizar_nombre(" ".join(
        f"{d['pregunta']} {d.get('texto_afectado') or ''}" for d in dudas
    ))

    olvidados, vistos = [], set()
    for nombre, ids in buscados:
        if set(ids) & ids_atendidos:
            continue
        # variante del nombre de alguien ya atendido (ej. buscó "Camilo Prueva" y "Camilo")
        if any(fuzz.WRatio(nombre, otro, processor=normalizar_nombre) >= 80 for otro in nombres_atendidos):
            continue
        if fuzz.partial_ratio(normalizar_nombre(nombre), texto_dudas) >= 85:
            continue
        clave = frozenset(ids) or normalizar_nombre(nombre)
        if clave in vistos:
            continue
        vistos.add(clave)
        olvidados.append({
            "pregunta": f"¿Qué registro para {nombre}? No me quedó claro en el mensaje.",
            "texto_afectado": nombre,
        })
    return olvidados


def procesar_mensaje_con_agente(db: Session, texto: str, reportado_por: str, debug: bool = False) -> dict:
    """
    Envía el mensaje al agente. Devuelve un diccionario con:
    - tipo: "accion_pendiente_confirmacion" | "lote_pendiente_confirmacion"
            | "consulta_resuelta" | "ambigua" | "ignorado"
    - contenido: dict con la tool y sus argumentos (acción) o texto (consulta/ambigua)
    - uso: tokens sumados de todas las llamadas al modelo de este mensaje
    """
    system = _armar_system(obtener_catalogo_para_prompt(db))
    # quién reporta NO va al modelo: desde el webhook llega como número de
    # teléfono, y con ese número en el contexto el modelo mezclaba operaciones
    # en los lotes (le asignaba a un cliente el pago de otro). No lo necesita
    # para interpretar; el código lo agrega a cada operación (ver abajo).
    from app.services import fechas
    contexto = f"Hoy es {fechas.hoy().isoformat()}.\nMensaje: \"{texto}\""
    uso = {campo: 0 for campo in CAMPOS_USO}
    uso["llamadas"] = 0

    # historial de la conversación con el modelo; crece en cada turno con
    # lo que pidió (assistant) y los resultados que le devolvemos (user)
    mensajes = [{"role": "user", "content": contexto}]
    # (nombre buscado, ids encontrados) de cada buscar_cliente, para verificar
    # al final que nadie del mensaje quedó sin operación ni pregunta
    buscados: list[tuple[str, list[int]]] = []

    for turno in range(MAX_TURNOS):
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=4096,
            system=system,
            tools=TOOLS,
            # "any" obliga al modelo a llamar alguna tool en cada turno, así
            # nunca responde con texto suelto y siempre sabemos cómo clasificar
            tool_choice={"type": "any"},
            messages=mensajes,
        )

        uso["llamadas"] += 1
        for campo in CAMPOS_USO:
            uso[campo] += getattr(response.usage, campo, 0) or 0

        # separamos lo que respondió el modelo: llamadas a tools y texto suelto
        tool_calls = [block for block in response.content if block.type == "tool_use"]
        texto_respuesta = [block.text for block in response.content if block.type == "text"]

        if debug:
            print(f"\n--- Turno {turno + 1} --- uso: {response.usage}")
            if texto_respuesta:
                print(f"TEXTO: {' '.join(texto_respuesta)}")
            for tc in tool_calls:
                print(f"TOOL: {tc.name} | ARGS: {tc.input}")

        if not tool_calls:
            # el modelo debería SIEMPRE cerrar con una tool explícita -- esto es
            # un fallback defensivo, no el camino esperado
            if debug:
                print(">>> ambigua (sin tool call, caso inesperado)\n")
            return {"tipo": "ambigua", "inmediata": True, "uso": uso,
                    "contenido": " ".join(texto_respuesta) or "No pude interpretar el mensaje."}

        # 0. Si se cortó por límite de tokens, un tool_use puede venir incompleto:
        #    no ejecutamos nada a medias.
        if response.stop_reason == "max_tokens":
            return {"tipo": "ambigua", "inmediata": True, "uso": uso,
                    "contenido": "El mensaje trae demasiadas operaciones para procesarlas juntas. ¿Puedes enviarlo en partes?"}

        dudas_modelo = [
            {"pregunta": tc.input["pregunta"], "texto_afectado": tc.input.get("texto_afectado"),
             "es_consulta": bool(tc.input.get("es_consulta"))}
            for tc in tool_calls if tc.name == "pedir_aclaracion"
        ]

        # 1. ESCRITURAS: el modelo puede mandar varias en un turno (reporte de turno).
        #    Las recogemos todas; las que no cuadran con el catálogo pasan a "dudas"
        #    sin tumbar a las demás.
        escrituras = [tc for tc in tool_calls if tc.name in TOOLS_ESCRITURA]
        if escrituras:
            acciones, dudas = [], list(dudas_modelo)
            for tc in escrituras:
                entrada = completar_montos(db, tc.name, restaurar_monto(tc.name, tc.input, texto))      # cantidad × precio lo calcula el backend
                pregunta_cliente = validar_cliente_referencia(entrada) or validar_pago_deuda(db, tc.name, entrada)
                pregunta_cliente = pregunta_cliente or (None if _nombre_ya_confirmado(texto)
                                                         else pregunta_nombre_parcial(db, buscados, entrada))
                if pregunta_cliente:
                    dudas.append({"pregunta": pregunta_cliente, "texto_afectado": None})
                    continue
                herramienta = tc.name
                abono = como_abono(db, herramienta, entrada)
                if abono:
                    herramienta, entrada = abono       # pagó menos del precio de la membresía: es un abono, se propone como tal
                motivo = validar_montos_contra_catalogo(db, herramienta, entrada)
                if motivo:
                    dudas.append({
                        "pregunta": pregunta_monto_no_cuadra(db, herramienta, entrada, motivo),
                        "texto_afectado": None,
                    })
                else:
                    acciones.append({"tool": herramienta,
                                     "argumentos": {**entrada, "reportado_por": reportado_por}})

            olvidados = _personas_sin_atender(db, buscados, escrituras, dudas)
            if debug and olvidados:
                print(f">>> personas sin operación ni duda: {[d['texto_afectado'] for d in olvidados]}")
            dudas += olvidados

            if not acciones:
                return {"tipo": "ambigua", "contenido": unir_preguntas(dudas), "dudas": dudas, "uso": uso}

            if len(acciones) == 1 and not dudas:   # el caso de siempre: una sola operación
                return {"tipo": "accion_pendiente_confirmacion", "uso": uso, "contenido": {
                    "tool": acciones[0]["tool"], "argumentos": acciones[0]["argumentos"],
                    "mensaje_original": texto, "reportado_por": reportado_por,
                }}

            return {"tipo": "lote_pendiente_confirmacion", "uso": uso, "contenido": {
                "acciones": acciones, "dudas": dudas,
                "mensaje_original": texto, "reportado_por": reportado_por,
            }}

        # 2. CIERRE de consulta (igual que antes)
        respuesta_call = next((tc for tc in tool_calls if tc.name == "responder_consulta"), None)
        if respuesta_call is not None:
            return {"tipo": "consulta_resuelta", "contenido": respuesta_call.input["respuesta"], "uso": uso}

        # 3. CIERRE por ambigüedad: una o varias dudas juntas en una sola pregunta.
        #    Si TODAS son sobre una consulta (alguien espera la respuesta ahora), se pregunta al
        #    momento en el grupo y no se guarda como duda numerada: no hay nada que registrar después.
        if dudas_modelo and all(d["es_consulta"] for d in dudas_modelo):
            return {"tipo": "ambigua", "inmediata": True, "uso": uso, "contenido": unir_preguntas(dudas_modelo)}
        if dudas_modelo:
            return {"tipo": "ambigua", "contenido": unir_preguntas(dudas_modelo), "dudas": dudas_modelo, "uso": uso}

        # 3b. CIERRE por mensaje sin relevancia. Va DESPUÉS de todo lo demás a propósito:
        #     si en el mismo turno viene una escritura, una consulta o una duda, eso gana;
        #     ignorar es la salida que menos daño puede hacer si el modelo se equivoca.
        ignorar_call = next((tc for tc in tool_calls if tc.name == "ignorar"), None)
        if ignorar_call is not None:
            return {"tipo": "ignorado", "contenido": ignorar_call.input.get("motivo", ""), "uso": uso}

        # 4. ninguna tool de cierre -- son solo lecturas intermedias, seguimos el loop.
        #    Guardamos en el historial lo que pidió el modelo (assistant) y le
        #    devolvemos un tool_result por CADA lectura (la API lo exige), para
        #    que en el próximo turno decida con esos datos.
        mensajes.append({"role": "assistant", "content": response.content})
        resultados_de_este_turno = []
        for tc in tool_calls:
            resultado_tool = ejecutar_tool(db, tc.name, tc.input, mensaje_original=texto)
            if tc.name == "buscar_cliente":
                buscados.append((tc.input["nombre"], [c["id"] for c in resultado_tool["clientes"]]))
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
    return {"tipo": "ambigua", "inmediata": True, "uso": uso,
            "contenido": "No logré completar la interpretación de este mensaje."}


def procesar_respuesta_aclaracion(db: Session, aclaracion, respuesta_texto: str, reportado_por: str,
                                  pregunta: str | None = None) -> dict:
    """
    Cuando alguien responde a una pregunta de aclaración, juntamos el mensaje
    original + la pregunta + la respuesta en un solo texto y lo volvemos a pasar
    por el agente, como si fuera un mensaje nuevo con toda la información.
    """
    mensaje_combinado = (
        f"Mensaje original: \"{aclaracion.mensaje_original}\"\n"
        f"Pregunta que se hizo: \"{pregunta or aclaracion.pregunta_generada}\"\n"
        f"Respuesta recibida: \"{respuesta_texto}\""
    )
    resultado = procesar_mensaje_con_agente(db, mensaje_combinado, reportado_por=reportado_por)
    return resultado


def _registrar_directo(db: Session, accion: AccionPendiente) -> dict:
    """
    CONFIRMAR_ACCIONES=false: se ejecuta la acción sin pedir sí/no. Pasa por la misma ruta
    que un "sí" (así los lotes se comportan igual) y el bot NO escribe nada en el grupo:
    queda en el reporte del día. Los errores sí se avisan; un fallo silencioso sería un
    pago que nadie sabe que no quedó.
    """
    accion_id = accion.id
    try:
        r = procesar_respuesta_confirmacion(db, accion.telefono, "sí", accion=accion)
    except Exception as e:
        db.rollback()
        pendiente = db.get(AccionPendiente, accion_id)
        pendiente.estado = EstadoAccionPendiente.EXPIRADA   # que un "ok" posterior no la reviva
        db.commit()
        return {"status": "error_registro", "mensaje_bot": (
            f"⚠️ No pude registrar eso ({e}). El mensaje quedó guardado; repórtalo de nuevo o corrígelo en el dashboard.")}
    if r["tipo"] == "error":
        return {"status": "error_registro", "mensaje_bot": r["mensaje_bot"]}
    resultado = {"status": "accion_ejecutada", "resultado": r["resultado"]}
    if r.get("fallidas"):   # lote con operaciones que fallaron: eso sí se avisa
        resultado["mensaje_bot"] = r["mensaje_bot"]
    return resultado


def manejar_resultado_agente(db: Session, resultado_agente: dict, telefono: str,
                               contenido: str, reportado_por: str, forzar_directo: bool = False,
                               duda: dict | None = None) -> dict:
    """
    `duda` ({"id", "respuesta"}) cuando el mensaje es la respuesta a una duda: la propuesta la lleva y la duda
    se cierra al confirmarla (si se rechaza, sigue pendiente).
    Toma el resultado de procesar_mensaje_con_agente() y decide qué hacer según su tipo.
    Lo que devuelva con "mensaje_bot" es lo que el bot escribe en el grupo; sin esa clave, calla.
      - acción / lote: se guarda como pendiente y se pide sí/no, o (CONFIRMAR_ACCIONES=false)
        se registra directo y en silencio.
      - consulta: se responde al momento.
      - ambigua: cada duda se guarda con su número (D12) y sale en el reporte del día. Con
        PREGUNTAR_DUDAS=true (por defecto) además se pregunta al momento en el grupo; se responde
        con "D12 <respuesta>" (ver resolver_duda).
      - ignorado: silencio.
    """
    tipo = resultado_agente["tipo"]

    if tipo in ("accion_pendiente_confirmacion", "lote_pendiente_confirmacion"):
        datos = resultado_agente["contenido"]
        if tipo == "accion_pendiente_confirmacion":
            tool, argumentos = datos["tool"], datos["argumentos"]
        else:
            tool, argumentos = "lote", {"acciones": datos["acciones"], "dudas": datos["dudas"]}
        ids_dudas = []
        if (tipo == "lote_pendiente_confirmacion" and datos["dudas"] and confirmar_acciones()
                and not forzar_directo and preguntar_dudas()):
            # las dudas salen YA, con su número, junto a la propuesta: así se pueden contestar sin esperar el sí
            creadas = guardar_dudas(db, telefono=telefono, dudas=datos["dudas"], reportado_por=reportado_por,
                                    mensaje_por_defecto=contenido)
            ids_dudas = [a.id for a in creadas]
            argumentos = {**argumentos, "dudas": [], "dudas_ids": ids_dudas}
        if duda is not None:
            argumentos = {**argumentos, MARCA_DUDA: duda}
        accion = guardar_accion_pendiente(
            db, telefono=telefono, tool=tool, argumentos=argumentos,
            mensaje_original=datos["mensaje_original"], reportado_por=datos["reportado_por"],
        )
        if forzar_directo or not confirmar_acciones():
            return _registrar_directo(db, accion)
        if tipo == "accion_pendiente_confirmacion":
            mensaje = formatear_confirmacion(tool, argumentos, db=db)
        else:
            mensaje = formatear_confirmacion_lote(db, datos["acciones"], datos["dudas"], ids_dudas=ids_dudas or None)
        resultado = {"status": "esperando_confirmacion", "mensaje_bot": mensaje}
        if ids_dudas:
            # dos mensajes: primero la propuesta (sí/no), enseguida las dudas con su número
            resultado["mensajes_extra"] = [formatear_preguntas(creadas)]
        return resultado

    if tipo == "consulta_resuelta":
        return {"status": "consulta_resuelta", "resultado": resultado_agente["contenido"]}

    if tipo == "ignorado":
        return {"status": "ignorado", "motivo": resultado_agente["contenido"]}

    # ambigua
    if resultado_agente.get("inmediata"):
        # el agente no pudo procesar el mensaje (no es una duda sobre los datos): se avisa al momento
        return {"status": "no_procesado", "mensaje_bot": resultado_agente["contenido"]}
    dudas = resultado_agente.get("dudas") or [{"pregunta": resultado_agente["contenido"], "texto_afectado": None}]
    creadas = guardar_dudas(db, telefono=telefono, dudas=dudas, reportado_por=reportado_por,
                            mensaje_por_defecto=contenido)
    resultado = {"status": "ambigua_guardada", "aclaraciones": [a.id for a in creadas]}
    if preguntar_dudas():
        resultado["mensaje_bot"] = formatear_preguntas(creadas)
    return resultado


def resolver_duda(db: Session, aclaracion_id: int, texto_respuesta: str, telefono: str,
                  reportado_por: str, forzar_directo: bool = False, implicita: bool = False,
                  otras: list | None = None, reescribir_pregunta: bool = True) -> dict | None:
    """
    Alguien escribió "D12 <respuesta>" (o, con implicita=True, contestó sin número dentro de la ventana
    de ACLARACION_VENTANA_MINUTOS: si no era la respuesta devuelve None). Como lo escribió a propósito, aquí SÍ se contesta en el grupo.
    La duda queda RESUELTA solo si con la respuesta el agente ya puede actuar; si sigue sin quedar
    claro, queda PENDIENTE con la pregunta actualizada.
    """
    aclaracion = db.get(Aclaracion, aclaracion_id)
    if aclaracion is None:
        return {"status": "duda_no_encontrada", "mensaje_bot": f"No encuentro la duda D{aclaracion_id}."}
    if aclaracion.estado != EstadoAclaracion.PENDIENTE:
        return {"status": "duda_ya_resuelta", "mensaje_bot": f"D{aclaracion_id} ya estaba resuelta."}
    if not implicita and es_cierre_manual(texto_respuesta):
        resolver_aclaracion(db, aclaracion_id, respuesta="(cerrada a mano)")
        return {"status": "duda_cerrada", "mensaje_bot": f"✅ D{aclaracion_id} cerrada, no registré nada."}
    if not texto_respuesta:
        return {"status": "duda_sin_respuesta", "mensaje_bot": (
            f"Escribe la respuesta después del número. Ejemplo: D{aclaracion_id} 50 mil mensualidad")}

    # varias dudas del mismo mensaje con una sola respuesta (se citó el aviso): el modelo las ve todas juntas
    otras = [o for o in (otras or []) if o.id != aclaracion.id and o.estado == EstadoAclaracion.PENDIENTE]
    preguntas = None
    if otras:
        preguntas = " ".join(f"D{a.id}: {a.pregunta_generada}" for a in [aclaracion, *otras])
    extra = {"pregunta": preguntas} if preguntas else {}
    resultado = procesar_respuesta_aclaracion(db, aclaracion, texto_respuesta, reportado_por=reportado_por, **extra)
    marca = {"id": aclaracion_id, "respuesta": texto_respuesta}
    if otras:
        marca["otras"] = [o.id for o in otras]

    if implicita and resultado["tipo"] in ("ignorado", "consulta_resuelta"):
        # no era la respuesta a la pregunta (sin D<n> puede ser un mensaje nuevo): la duda sigue
        # pendiente y quien llama procesa el mensaje como uno normal
        return None

    if resultado["tipo"] in ("ambigua", "ignorado", "consulta_resuelta"):
        if resultado["tipo"] == "ambigua" and reescribir_pregunta:
            # solo una respuesta explícita (D<n> o cita) cambia la pregunta: una respuesta «adivinada» sin número
            # no debe ensuciarla con texto de otro reporte
            aclaracion.pregunta_generada = resultado["contenido"]
            db.commit()
        return {"status": "duda_pendiente",
                "mensaje_bot": f"D{aclaracion_id} sigue pendiente: {aclaracion.pregunta_generada}"}

    if confirmar_acciones() and not forzar_directo:
        # hay sí/no de por medio: la duda se cierra al confirmar, no antes
        final = manejar_resultado_agente(db, resultado, telefono=telefono, contenido=texto_respuesta,
                                         reportado_por=reportado_por,
                                         duda=marca)
        return final
    for id_duda in [aclaracion_id, *marca.get("otras", [])]:
        resolver_aclaracion(db, id_duda, respuesta=texto_respuesta)
    final = manejar_resultado_agente(db, resultado, telefono=telefono, contenido=texto_respuesta,
                                     reportado_por=reportado_por, forzar_directo=forzar_directo)
    if "mensaje_bot" not in final:
        final["mensaje_bot"] = f"✅ D{aclaracion_id} resuelta."
    return final
