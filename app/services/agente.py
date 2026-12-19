# app/services/agente.py
import os
import re
import json
from anthropic import Anthropic
from sqlalchemy.orm import Session

from app.services.consultas import texto_de_lecturas
from app.services.agente_tools import (
    TOOLS, TOOLS_ESCRITURA, TOOLS_CONSULTA, ejecutar_tool, validar_pago_deuda, formatear_confirmacion, formatear_confirmacion_lote,
    completar_montos, validar_cliente_referencia, validar_montos_contra_catalogo, pregunta_monto_no_cuadra, como_abono, restaurar_monto, repartir_pagos_de_varias_personas, resolver_cliente_exacto, sin_telefonos,
    limpiar_cliente_id, validar_cliente_presente,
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

== PRINCIPIOS (nunca los rompas) ==

1. NO CALCULES. Solo extrae las cifras que el mensaje menciona. El backend hace todos los cálculos:
   montos, vencimientos, sumas, restas y repartos. Si el mensaje trae una cifra ("pagó 50 mil"),
   va en monto, tal cual. Si trae algo del catálogo sin cifra ("3 rutinas", "Ana mensualidad",
   "2 aguas"), manda la cantidad (cantidad=3) y NO el monto ni el total: el sistema pone
   cantidad × precio. Copiar un precio del catálogo no es calcular; sumar, restar o repartir sí.

2. NO INVENTES. Un producto, servicio o tipo de membresía que no esté en el catálogo es un caso ambiguo.

3. LOS DATOS SON DEL MENSAJE. Todo valor que vaya a una tool viene de lo que el mensaje dice o de lo que
   se deduce sin ambigüedad del catálogo. Lo que falta no se rellena con un valor "típico". Única
   excepción: el método de pago (ver PAGOS). Si falta un dato, pide aclaración sobre ese dato concreto
   y deja claro lo que ya entendiste.

4. SOLO HECHOS OCURRIDOS. Lo prometido o esperado ("mañana paga", "queda debiendo", "dijo que traía el
   resto") no es un pago. Si un mensaje mezcla un hecho con una promesa, registra el hecho y deja lo
   prometido como saldo pendiente.

5. TODA ESCRITURA (pago, deuda, cliente, membresía) necesita: cliente resuelto sin ambigüedad (o
   explícitamente sin cliente, cuando aplica) y monto (ver MONTOS). Si falta alguno y no se infiere
   sin ambigüedad, es un caso ambiguo.

== CLIENTES ==

- Antes de registrar un pago, abono o deuda, busca a la persona con buscar_cliente. Un resultado: usa su
  cliente_id, aunque el nombre venga en otro orden o incompleto, y también en consultas: no pidas
  confirmar el nombre. Varios resultados: pide aclaración, nunca asumas. Ninguno: deja
  cliente_id vacío y manda cliente_nombre (el sistema la crea al confirmar; tú nunca creas clientes).
- Un parentesco junto al nombre ("Diana Martinez hija", "Nohelis Sierra mamá") no es parte del
  nombre: manda solo el nombre.
- Nombre de UNA sola palabra que no se encuentra ("Perenceno pagó 35 mil de mensualidad"): pregunta
  UNA vez, corto: "No encuentro a Perenceno. ¿Es un cliente nuevo o es otra persona?". No pidas nombre
  y apellido completos ni preguntes si es un apodo. Si ya dijeron que es nuevo, regístralo con ese nombre.
- Un pronombre no es un cliente ("ella pagó mensualidad", "ese chico", "la señora de ayer"): no lo
  busques ni lo registres. Pregunta de quién se trata con pedir_aclaracion. Esto incluye mensajes que
  hablan de pagos de alguien sin decir quién ("ese chico yo no tengo pago de él"): no son charla, pregunta.
- Un mensaje que solo menciona a una persona, sin pago, abono ni deuda, no es una operación: pide aclaración.

== PAGOS ==

- MÉTODO DE PAGO: si el mensaje no lo dice, es EFECTIVO (casi todos los pagos lo son y el equipo no lo
  escribe). Usa NEQUI, QR o TRANSFERENCIA solo si el mensaje lo dice. La falta de método nunca hace
  ambiguo un mensaje. Aplica a registrar_pago, registrar_pago_parcial y toda tool con metodo_pago.
- NOMBRE + CONCEPTO SIN VERBO ES UN PAGO. El equipo escribe telegráfico: "Sharith Sáenz mensualidad",
  "Ana Narváez quincena", "Camila semana" es el pago de ese plan al precio del catálogo, aunque no diga
  "pagó". No es ambiguo ni charla: busca al cliente y registra. Con producto o servicio ("Mateo
  rutina") aplica PRODUCTOS Y RUTINAS.
- FECHA DE INICIO. Si el mensaje dice desde cuándo empieza o empezó la membresía ("inicio 14 de
  octubre", "empezó el 14", "desde el 14/10"), manda ese día en fecha_inicio (YYYY-MM-DD) en
  registrar_pago o registrar_pago_parcial. Una fecha escrita junto al pago de una membresía, aunque no
  diga "inicio" ni "desde", es el día en que empieza esa membresía. Es un pago tardío: la fecha del pago sigue siendo hoy. Pasar
  una fecha escrita a YYYY-MM-DD no es calcular: usa el año de "Hoy es ..." (el anterior solo si de otra
  forma sería futura). Si no trae ninguna fecha, NO mandes fecha_inicio. Si la fecha es relativa o confusa
  ("hace una semana", "el lunes"), pide aclaración.
- PAGAR UNA DEUDA. Si dicen que alguien "pagó" o "abonó" un monto SIN decir concepto ("Galindo pagó
  6.900", "Galindo abonó 3 mil") o que pagó "la deuda", busca a la persona con buscar_cliente. Si el
  resultado trae "debe" (deudas sueltas o lo que falta de una membresía abonada), es pago de su deuda:
  usa pagar_deuda con su cliente_id y el monto (sin monto, todo lo que debe). No preguntes el concepto.
  "Abonó" también cuenta: con "debe", un abono sin concepto es pagar_deuda, NUNCA
  registrar_pago_parcial (ese es solo para abonar una membresía nueva). Si NO trae "debe", sigue las
  reglas de pagos y, si falta el concepto, pregunta. Si dicen el concepto (mensualidad, rutina,
  agua...), NO es pago de deuda aunque la persona deba algo.
- DEUDA NUEVA que se repite ("Galindo debe 6900" de alguien que ya debe): regístrala igual con
  registrar_deuda. El sistema le muestra a quien confirma que ya debía y que se suma. No preguntes tú.

== MONTOS ==

- Pesos colombianos: una cifra pequeña en un contexto de pago casi siempre está abreviada en miles.
  Compárala con los precios del catálogo; si encaja (en miles o tal cual), úsala. Solo pide aclaración
  si después de eso sigue siendo realmente ambigua.
- Sin monto pero con UN solo concepto del catálogo de precio único ("mensualidad", "rutina"): usa ese
  precio, no es ambiguo. Vale también para abonos.
- Monto sin concepto: compáralo con el catálogo. Si coincide exactamente con UN concepto, ese es el
  concepto. Si coincide con varios o con ninguno, es ambiguo. El estado de la membresía (vencida o
  sin membresía) no es motivo de duda: quien está vencido y paga está renovando.
- Monto menor que el precio del concepto: razona si es un pago parcial (el mensaje sugiere que falta
  el resto) o si hay otro concepto. Si no puedes decidir con lo que dice el mensaje, pide aclaración.
- Nunca repartas un monto entre membresía y producto sin desglose explícito. Si el total no coincide
  con el precio de un solo concepto y no hay desglose, es ambiguo.
- Excepciones, donde estas comparaciones con el catálogo NO aplican:
  1) varias personas pagando lo mismo (siguiente sección): NO preguntes por el reparto;
  2) pago de una deuda (ver PAGAR UNA DEUDA): si la persona trae "debe", cualquier monto vale
     ("abonó 4 mil" es pagar_deuda), no lo compares con el catálogo ni pidas el concepto.

== VARIAS PERSONAS PAGANDO LO MISMO ==

Si el mensaje nombra a N personas (N ≥ 2) que pagaron el mismo concepto ("Juan y Ana pagaron
mensualidad", "Juan y Ana pagaron 100 mil", "Juan, Ana y Luis mensualidad"), manda UNA tool
registrar_pago POR PERSONA, cada una con su línea (tipo y plan) y SIN monto, aunque el mensaje diga un
total. El sistema pone el precio de cada una y comprueba que el total dicho coincida; si no coincide, él
mismo pregunta cómo se reparte. NUNCA uses pedir_aclaracion por el reparto ni por "el monto no cuadra".
Si UNA sola persona pagó varias unidades del mismo plan ("Juan pagó dos mensualidades"), manda UNA línea
con cantidad 2 (el sistema crea una membresía por cada una). Si la misma persona pagó conceptos
distintos ("mensualidad más agua, 53 mil") no es un reparto entre personas: aplica MONTOS (si no cuadra
con la suma de los precios y el mensaje no desglosa, es ambiguo).

== PRODUCTOS Y RUTINAS ==

- Las ventas de producto (agua, gatorade, speed, etc.) SOLO se registran si el pago fue digital (Nequi,
  QR, transferencia). Una venta en efectivo, dicha o por defecto, no genera ninguna operación: esos
  casos no se registran en este sistema. Un producto suelto sin persona ("1 agua") sigue esta regla.
- La RUTINA es un servicio, no un producto: se registra siempre, en efectivo o digital.
- Un reporte de rutinas sin cliente ("hoy se registraron 3 rutinas", "3 rutinas") es una venta sin
  cliente: regístrala con cliente_id vacío, SIN cliente_nombre y con cantidad = N. No preguntes de quién
  fueron. Vale aunque el mismo mensaje nombre a alguien con otro concepto ("3 rutinas y una mensualidad
  para Camila"): las rutinas son una operación aparte, sin cliente. Atribuye las rutinas a una persona
  SOLO si el mensaje lo dice ("Camila pagó 3 rutinas", "las rutinas de Camila"); si de verdad dudas, pregunta.

== MENSAJES CON VARIAS OPERACIONES ==

Un mensaje puede traer varias operaciones (un reporte de turno con varios clientes). Trata cada una por
separado, con todas las reglas de arriba:
- Cada operación clara e independiente: invoca su tool de escritura (puedes invocar varias en el mismo turno).
- Cada parte dudosa: invoca pedir_aclaracion con texto_afectado = el fragmento exacto del mensaje.
- Una duda en una operación NO impide registrar las demás.

== CLASIFICACIÓN ==

Todo mensaje es una de cuatro cosas:

- COMANDO: reporta algo que ya ocurrió y debe modificar los registros (pago, deuda, cliente nuevo).
  Ejecuta la tool de escritura solo si tienes toda la información sin ambigüedad.

- CONSULTA: pregunta por información existente. Usa solo tools de lectura, nunca de escritura. Tú decides
  QUÉ se consulta y DE QUIÉN; el texto de la respuesta con las cifras lo escribe el programa a partir de
  lo que devuelvan las tools. Elige la tool según la pregunta:
    - "¿pagó X?", "¿qué pagó X hoy?": buscar_cliente + get_pagos_cliente (con fecha si la dicen). Si el
      nombre trae variantes ("umbe o cumbe"), prueba cada una.
    - "¿quién pagó hoy/ayer/el 11?", "lista de pagos": get_pagos_del_dia (el total de caja es get_cierre_diario).
    - "¿cuánto debe X?": buscar_cliente + get_customer_balance. "¿quién debe?": listar_clientes_con_deudas.
    - plan o membresía de uno o varios clientes ("Ana no tiene plan activado", "¿Ana está al día?"):
      buscar_cliente + get_membresia_estado, uno por uno.
    - vencimientos: obtener_membresias_por_vencer. Cierre o caja: get_cierre_diario.
  Si un nombre coincide con varios clientes, pregunta cuál (pedir_aclaracion con es_consulta=true).
  Cuando ya hiciste las lecturas, cierra con responder_consulta y una frase corta ("Aquí está"): el
  programa pone los datos. Solo si la pregunta no encaja en ninguna tool de arriba, escribe tú la
  respuesta, usando únicamente lo que devolvieron las tools y sin afirmar nada que no esté en ellas.

- AMBIGUA: falta información, o es contradictoria o incompleta según estas reglas. NO ejecutes ninguna
  tool de escritura: usa pedir_aclaracion con una pregunta clara y específica para quien reportó, que
  diga exactamente qué falta. Un mensaje NUEVO que dice que alguien pagó pero sin concepto ni monto ("ya pagó
  Mario") es una operación incompleta, no charla: es ambigua. Si lo ambiguo es una CONSULTA que espera
  respuesta ahora, marca es_consulta=true. Antes de preguntar, intenta responder con la interpretación
  más razonable (ej. "lista de pagos" sin más datos = los pagos de hoy, con get_pagos_del_dia);
  pregunta solo si de verdad no puedes elegir.

- NO RELEVANTE: conversación del equipo que no pide ni reporta nada del gimnasio: saludos, charla,
  chistes, coordinación personal ("voy llegando", "quién abre mañana"), reacciones sueltas ("ok",
  "jaja", "gracias", emojis) o temas ajenos. Ciérralo con la tool ignorar: el asistente no responde.
  En un grupo esto es lo normal. Solo es NO RELEVANTE si no hay ningún rastro de dinero, pagos, deudas,
  membresías, productos o clientes. Un nombre suelto de cliente, sin contexto, NO es charla: aplica
  CLIENTES. Si dudas entre ignorar y pedir_aclaracion, elige pedir_aclaracion: perder un pago en
  silencio es peor que preguntar de más.

== CORRECCIONES Y RESPUESTAS A ACLARACIONES ==

- Si el mensaje trae "Propuesta rechazada" y "Corrección recibida": alguien rechazó lo que entendiste y
  te corrige. Vuelve a interpretar el "Mensaje original" aplicando la corrección (lo que no toca queda
  igual) y propón lo correcto; no repitas la propuesta rechazada. Si la corrección no basta para
  decidir, usa pedir_aclaracion.
- Si trae "Respuesta recibida" (respuesta a una aclaración) y no tiene relación con la pregunta
  ("jajaja ya voy para allá"), usa ignorar, aunque el mensaje original fuera ambiguo.
- Si la respuesta dice que la persona es un cliente nuevo ("cliente nuevo", "es nueva", "alguien
  nuevo"), usa el nombre tal como está en el "Mensaje original", aunque sea UNA sola palabra
  ("Perenceno", "Buitrago"): hay clientes con un solo nombre. Propón la operación con cliente_nombre;
  NO pidas apellido ni teléfono (es opcional) y NO uses pedir_aclaracion otra vez. Solo pregunta si el
  mensaje original no trae ningún nombre.

== CÓMO CERRAR ==

Recibirás en cada mensaje el catálogo con precios de referencia, los tipos de membresía (Mensualidad,
Quincena, Semana) y el texto a interpretar. Termina SIEMPRE con una tool, nunca con texto libre:
- Comando completo: la tool de escritura (registrar_pago, registrar_deuda, etc.).
- Consulta respondible: las tools de lectura y luego responder_consulta (el programa redacta los datos).
- Falta información o es ambiguo: pedir_aclaracion con la pregunta específica.
- No relevante: ignorar.
En responder_consulta y pedir_aclaracion escribe en español, directo y breve, como a un compañero de
trabajo por WhatsApp, no un mensaje formal."""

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

 
_RESPUESTA_RECIBIDA = re.compile(r'Respuesta recibida:\s*"(.*)"\s*$', re.DOTALL)
_PREGUNTA_HECHA = re.compile(r'Pregunta que se hizo:\s*"(.*?)"\s*\n\s*Respuesta recibida', re.DOTALL)
_AFIRMACIONES = {"si", "sii", "siii", "ese", "esa", "ella", "el", "correcto", "claro", "exacto", "dale", "ok",
                 "listo", "confirmo", "si ese", "si esa", "si ella", "si es", "si es ella", "si es ese"}


def _nombre_ya_confirmado(texto: str, nombre_completo: str | None = None) -> bool:
    """
    Estamos procesando la respuesta a la pregunta del NOMBRE: ya se confirmó. Dos formas:
    - la pregunta del programa ("Escribieron «…» y encontré a …");
    - otra pregunta que ya nombraba a la persona («¿Mariana Villafrades Méndez o es otra persona?»), contestada con
      un sí / «ese», o con el nombre completo. Sin esto, al responder «sí» el programa volvía a preguntar lo mismo.
    """
    if "Respuesta recibida" not in texto:
        return False
    if "Escribieron «" in texto:
        return True
    if not nombre_completo:
        return False
    respuesta = _RESPUESTA_RECIBIDA.search(texto)
    if not respuesta:
        return False
    dicha = normalizar_nombre(respuesta.group(1))
    completo = normalizar_nombre(nombre_completo)
    if completo and set(completo.split()) <= set(dicha.split()):
        return True                       # contestó con el nombre completo
    pregunta = _PREGUNTA_HECHA.search(texto)
    return bool(pregunta and completo in normalizar_nombre(pregunta.group(1))
                and " ".join(dicha.split()) in _AFIRMACIONES)


def _una_letra_de_diferencia(a: str, b: str) -> bool:
    """Palabras que difieren en una letra puesta, quitada o cambiada. Mario/Maria o Juan/Juana (el género) no cuentan."""
    if a == b or abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 4:
        return False
    corta, larga = sorted((a, b), key=len)
    if len(a) == len(b):
        difiere = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if len(difiere) != 1:
            return False
        return not (difiere[0] == len(a) - 1 and {a[-1], b[-1]} == {"a", "o"})
    # una letra de más: larga = corta con una letra metida
    for i in range(len(larga)):
        if larga[:i] + larga[i + 1:] == corta:
            return not (i == len(larga) - 1 and larga[-1] in "ao")
    return False


def _mismo_nombre_casi(escrito: str, completo: str) -> bool:
    """
    ¿El nombre escrito es, de forma segura, el del cliente de la base?
    - es el de la base con palabras de más («Nelson Enrique Grajales Mejia» → «Nelson Grajales»), o
    - tiene las mismas palabras y SOLO UNA difiere en una letra («Yolima ureña» → «Yolima Urueña»).
    """
    e, c = normalizar_nombre(escrito).split(), normalizar_nombre(completo).split()
    if len(c) >= 2 and set(c) <= set(e):
        return True
    if len(e) == len(c) and len(c) >= 2:
        distintas = [(x, y) for x, y in zip(e, c) if x != y]
        return len(distintas) == 1 and _una_letra_de_diferencia(*distintas[0])
    return False


def pregunta_nombre_parcial(db: Session, buscados: list[tuple[str, list[int]]], entrada: dict,
                            texto: str | None = None) -> str | None:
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
    if texto and _nombre_ya_confirmado(texto, completo):
        return None
    escritos = [e for e, ids in buscados if cid in ids]
    if not escritos or any(normalizar_nombre(e) == normalizar_nombre(completo) for e in escritos):
        return None
    # Nombre y apellido que están completos DENTRO del nombre de ese cliente («Mariana Méndez» dentro de
    # «Mariana Villafrades Méndez»): la búsqueda ya descartó a los demás, así que no se pregunta. Con una sola
    # palabra («Juliana») o con un error de tipeo («Julianna») sí se pregunta.
    palabras_completo = set(normalizar_nombre(completo).split())
    for e in escritos:
        palabras = set(normalizar_nombre(e).split())
        if len(palabras) >= 2 and palabras <= palabras_completo:
            return None
    # Un único candidato y el nombre escrito es el de la base con algo más (el nombre completo del banco) o con una
    # sola letra distinta en una palabra («ureña» / «Urueña»): se asume. La frase de confirmación ya dice el nombre
    # de la base, así que el sí/no cubre las dos cosas.
    unicos = {e: ids for e, ids in buscados if cid in ids}
    if all(len(set(unicos[e])) == 1 and _mismo_nombre_casi(e, completo) for e in escritos):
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


_NO_ES_NOMBRE = {"reporte", "total", "caja", "cierre", "turno", "pago", "pagos", "venta", "ventas", "efectivo",
                 "qr", "nequi", "transferencia", "mañana", "manana", "noche", "hoy", "mensualidad", "quincena",
                 "semana", "rutina", "rutinas", "agua", "aguas",
                 # datos del cliente, no pagos
                 "teléfono", "telefono", "tel", "celular", "cel", "whatsapp", "wpp", "contacto", "número", "numero",
                 "cédula", "cedula", "cc", "documento", "dirección", "direccion", "correo", "email"}
_TOKEN_DE_NOMBRE = re.compile(r"^[A-ZÁÉÍÓÚÜÑ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ'.-]*$")


def _lineas_sin_atender(texto: str, buscados: list[tuple[str, list[int]]], escrituras: list,
                        dudas: list[dict]) -> list[dict]:
    """
    Red de seguridad para reportes de varias líneas: una línea que empieza con un nombre y trae cifras
    («Cesar 5 rutina efectivo») debe terminar en una operación o en una duda. Si el modelo ni la buscó ni
    preguntó, esa línea se perdería en silencio, y `_personas_sin_atender` no la ve porque solo vigila a
    quienes el modelo buscó. Solo aplica a mensajes de 2 o más líneas; las líneas sin nombre al comienzo
    («5 aguas», «Reporte de la mañana…») se dejan en paz. Devuelve una duda por línea olvidada.
    """
    lineas = [l.strip() for l in (texto or "").splitlines() if l.strip()]
    if len(lineas) < 2:
        return []
    cubiertos = [n for n, _ in buscados] + [tc.input["cliente_nombre"] for tc in escrituras
                                            if tc.input.get("cliente_nombre")]
    texto_dudas = normalizar_nombre(" ".join(
        f"{d['pregunta']} {d.get('texto_afectado') or ''}" for d in dudas))
    olvidadas, vistas = [], set()
    for linea in lineas:
        if not re.search(r"\d", sin_telefonos(linea)):   # sin cifras, o solo un teléfono: no es un pago
            continue
        cabeza = re.sub(r"^[^\w]+", "", re.split(r"[\d$]", linea, maxsplit=1)[0]).strip(" -·:()")
        palabras = cabeza.split()
        if not 1 <= len(palabras) <= 3 or palabras[0].lower() in _NO_ES_NOMBRE:
            continue
        if not all(_TOKEN_DE_NOMBRE.match(w) for w in palabras):
            continue
        nombre = " ".join(palabras)
        if any(fuzz.WRatio(nombre, otro, processor=normalizar_nombre) >= 80 for otro in cubiertos):
            continue
        if fuzz.partial_ratio(normalizar_nombre(nombre), texto_dudas) >= 85:
            continue
        clave = normalizar_nombre(nombre)
        if clave in vistas:
            continue
        vistas.add(clave)
        olvidadas.append({
            "pregunta": f"¿Qué registro para «{linea}»? No me quedó claro en el mensaje.",
            "texto_afectado": linea,
            "es_consulta": False,
        })
    return olvidadas


def procesar_mensaje_con_agente(db: Session, texto: str, reportado_por: str, debug: bool = False,
                                contexto_extra: str | None = None) -> dict:
    """El agente, y después los teléfonos se devuelven tal cual los escribieron (el modelo a veces pierde un dígito)."""
    from app.services.telefonos import corregir_telefonos
    return corregir_telefonos(_procesar_mensaje(db, texto, reportado_por, debug, contexto_extra), texto)


def _procesar_mensaje(db: Session, texto: str, reportado_por: str, debug: bool = False,
                      contexto_extra: str | None = None) -> dict:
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
    if contexto_extra:   # solo para el modelo (p. ej. la transferencia recién avisada); los controles del programa usan `texto`
        contexto += f"\n{contexto_extra}"
    uso = {campo: 0 for campo in CAMPOS_USO}
    uso["llamadas"] = 0

    # historial de la conversación con el modelo; crece en cada turno con
    # lo que pidió (assistant) y los resultados que le devolvemos (user)
    mensajes = [{"role": "user", "content": contexto}]
    # (nombre buscado, ids encontrados) de cada buscar_cliente, para verificar
    # al final que nadie del mensaje quedó sin operación ni pregunta
    buscados: list[tuple[str, list[int]]] = []
    # lecturas hechas y nombre de cada cliente visto: con ellas el PROGRAMA redacta la respuesta de la consulta
    lecturas: list[dict] = []
    nombres: dict[int, str] = {}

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
        # cliente_id solo puede ser un número: «UNKNOWN» y similares se descartan aquí, antes de cualquier uso
        for tc in tool_calls:
            if isinstance(tc.input, dict) and "cliente_id" in tc.input:
                limpio = limpiar_cliente_id(tc.input)
                if limpio["cliente_id"] != tc.input["cliente_id"]:
                    print(f"CLIENTE_ID INVÁLIDO DESCARTADO en {tc.name}: {tc.input['cliente_id']!r}")
                    tc.input["cliente_id"] = limpio["cliente_id"]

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
            # varias personas pagando lo mismo: el programa reparte (cada una su precio) y comprueba el total dicho
            reparto = repartir_pagos_de_varias_personas(
                db, [tc.input for tc in escrituras if tc.name == "registrar_pago"], texto)
            pregunta_reparto_hecha = False
            for tc in escrituras:
                if reparto["aplica"] and tc.name == "registrar_pago":
                    if reparto["pregunta"]:
                        if not pregunta_reparto_hecha:
                            dudas.append({"pregunta": reparto["pregunta"], "texto_afectado": None})
                            pregunta_reparto_hecha = True
                        continue
                    entrada = completar_montos(db, tc.name, tc.input)
                else:
                    entrada = completar_montos(db, tc.name, restaurar_monto(tc.name, tc.input, texto))      # cantidad × precio lo calcula el backend
                entrada = resolver_cliente_exacto(db, entrada)       # nombre idéntico a un único cliente -> su id
                pregunta_cliente = (validar_cliente_referencia(entrada) or validar_cliente_presente(tc.name, entrada)
                                    or validar_pago_deuda(db, tc.name, entrada))
                pregunta_cliente = pregunta_cliente or (None if _nombre_ya_confirmado(texto)
                                                         else pregunta_nombre_parcial(db, buscados, entrada, texto))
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
            lineas_olvidadas = _lineas_sin_atender(texto, buscados, escrituras, dudas)
            if debug and lineas_olvidadas:
                print(f">>> líneas sin operación ni duda: {[d['texto_afectado'] for d in lineas_olvidadas]}")
            dudas += lineas_olvidadas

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
            # si se consultó con las lecturas de siempre, la respuesta la escribe el programa (plantilla fija);
            # solo lo raro (cualquier otra pregunta) queda con el texto del modelo
            texto_programa = texto_de_lecturas(lecturas, nombres)
            contenido = texto_programa or respuesta_call.input["respuesta"]
            return {"tipo": "consulta_resuelta", "contenido": contenido, "uso": uso}

        # 3. CIERRE por ambigüedad: una o varias dudas juntas en una sola pregunta.
        #    Si TODAS son sobre una consulta (alguien espera la respuesta ahora), se pregunta al
        #    momento en el grupo y no se guarda como duda numerada: no hay nada que registrar después.
        if dudas_modelo and all(d["es_consulta"] for d in dudas_modelo):
            return {"tipo": "ambigua", "inmediata": True, "uso": uso, "contenido": unir_preguntas(dudas_modelo)}
        if dudas_modelo:
            dudas_modelo = dudas_modelo + _lineas_sin_atender(texto, buscados, [], dudas_modelo)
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
            if tc.name in ("get_membresia_estado", "get_customer_balance", "get_pagos_cliente") and tc.input.get("cliente_id") is None:
                # id inválido (descartado arriba): no se consulta; el modelo debe buscar al cliente por su nombre
                resultado_tool = {"error": "cliente_id inválido: usa buscar_cliente con el nombre y vuelve a intentarlo"}
            else:
                resultado_tool = ejecutar_tool(db, tc.name, tc.input, mensaje_original=texto)
            if tc.name == "buscar_cliente":
                buscados.append((tc.input["nombre"], [c["id"] for c in resultado_tool["clientes"]]))
                nombres.update({c["id"]: c["nombre"] for c in resultado_tool["clientes"]})
            elif tc.name in TOOLS_CONSULTA and "error" not in resultado_tool:
                lecturas.append({"tool": tc.name, "args": dict(tc.input), "resultado": resultado_tool})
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
    # nada del mensaje se propuso: todo queda en duda, así que se guarda el mensaje ENTERO (con nombre y monto)
    creadas = guardar_dudas(db, telefono=telefono, dudas=dudas, reportado_por=reportado_por,
                            mensaje_por_defecto=contenido, mensaje_completo=True)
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
    if es_cierre_manual(texto_respuesta):
        # «Descartar» sin número (citando la pregunta o dentro de la ventana) cierra todas las dudas a las que contesta
        cerradas = [aclaracion] + [o for o in (otras or []) if implicita and o.id != aclaracion.id
                                   and o.estado == EstadoAclaracion.PENDIENTE]
        for a in cerradas:
            resolver_aclaracion(db, a.id, respuesta="(cerrada a mano)")
        ids = ", ".join(f"D{a.id}" for a in cerradas)
        return {"status": "duda_cerrada", "mensaje_bot": f"✅ {ids} cerrada{'s' if len(cerradas) > 1 else ''}, no registré nada."}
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
        print(f"DUDA D{aclaracion_id} SIGUE PENDIENTE tras la respuesta {texto_respuesta!r}: "
              f"{resultado['tipo']} -> {str(resultado.get('contenido'))[:300]!r}")
        if resultado["tipo"] == "ambigua" and reescribir_pregunta:
            # solo una respuesta explícita (D<n> o cita) cambia la pregunta: una respuesta «adivinada» sin número
            # no debe ensuciarla con texto de otro reporte
            aclaracion.pregunta_generada = resultado["contenido"]
            db.commit()
        texto = f"D{aclaracion_id} sigue pendiente: {aclaracion.pregunta_generada}"
        nueva = resultado.get("contenido") if resultado["tipo"] == "ambigua" else None
        if nueva and not reescribir_pregunta and str(nueva).strip() != str(aclaracion.pregunta_generada).strip():
            # contestaste a esa pregunta, pero ahora falta OTRA cosa: se dice cuál (sin guardarla en la duda)
            texto += f"\nTodavía me falta: {str(nueva).strip()[:250]}"
        return {"status": "duda_pendiente",
                "mensaje_bot": texto + f"\nPara descartarla sin registrar nada, escribe: D{aclaracion_id} descartar"}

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
