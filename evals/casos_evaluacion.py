# evals/casos_evaluacion.py
"""
Set de evaluación construido a partir de mensajes REALES del chat de Power Gym
(export de WhatsApp). Cada caso está anotado a mano con la interpretación
correcta esperada, siguiendo las reglas absolutas del system prompt.

Cómo se clasificó cada caso:
- CONSULTA: pregunta de solo lectura, no modifica nada.
- ACCION: hay información suficiente y sin ambigüedad para ejecutar una tool
  de escritura (registrar_pago, registrar_deuda, registrar_pago_parcial, etc.)
- AMBIGUA: falta información esencial (monto, método, o el cliente es
  ambiguo), o el monto no cuadra con el catálogo sin desglose explícito.

Nota: varios mensajes reales del chat son REPORTES AGREGADOS de un turno
completo (ej. "Mañana del 15 de mayo: 2 aguas QR... Deysy hoyos mensualidad...")
o listas de vencimientos generadas por Nana/Mami. Esos son un tipo de mensaje
que el agente actual (V1, orientado a una operación por mensaje) todavía no
está diseñado para descomponer en múltiples eventos -- se dejan fuera de este
set por ahora y quedan anotados como candidato para una versión futura del
agente (extracción multi-evento por mensaje). Este set se enfoca en mensajes
de una sola operación, que es el caso de uso actual del agente.
"""

from dataclasses import dataclass, field
from enum import Enum


class TipoEsperado(str, Enum):
    ACCION = "accion_pendiente_confirmacion"
    CONSULTA = "consulta_resuelta"
    AMBIGUA = "ambigua"
    LOTE = "lote_pendiente_confirmacion"  # varias operaciones en un mensaje
    IGNORADO = "ignorado"  # charla sin nada del gimnasio: el bot no escribe


@dataclass
class CasoEvaluacion:
    mensaje: str
    reportado_por: str
    tipo_esperado: TipoEsperado
    tool_esperada: str | None = None  # solo aplica si tipo_esperado es ACCION
    notas: str = ""
    fuente: str = ""  # línea aproximada del _chat.txt original, para trazabilidad
    # Opcionales, para verificar a quién se le asigna cada operación (ACCION o LOTE):
    # - clientes_existentes: deben usarse por su cliente_id (no crearse de nuevo)
    # - clientes_nuevos: deben ir como cliente_nombre (se crean al confirmar)
    # Si se indica alguno, toda operación debe ser de una de esas personas:
    # una operación de alguien más es un pago inventado.
    # - dudas_sobre: personas que deben quedar como pregunta, no como operación
    clientes_existentes: list[str] = field(default_factory=list)
    clientes_nuevos: list[str] = field(default_factory=list)
    dudas_sobre: list[str] = field(default_factory=list)


CASOS: list[CasoEvaluacion] = [

    # ---------- CASOS CLAROS: pago único, todo explícito ----------

    CasoEvaluacion(
        mensaje="Daniel luna el 19 de mayo pago quincena",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO (método por defecto = efectivo): 'quincena' tiene un único precio en catálogo y sin método explícito se asume efectivo.",
        fuente="línea 219",
    ),
    CasoEvaluacion(
        mensaje="Ella pago mensualidad",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="Sin monto, sin método, y 'ella' es ambiguo sin el nombre del cliente en este mensaje aislado.",
        fuente="línea 957",
    ),
    CasoEvaluacion(
        mensaje="Alexandra pago $50.000 mes",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO (método por defecto = efectivo): monto explícito ($50.000) coincide con mensualidad; sin método explícito se asume efectivo. OJO: si el catálogo real no tiene mensualidad a $50.000 exactos, esto podría salir ambiguo en la práctica. Revisar contra precios reales.",
        fuente="línea 1607",
    ),
    CasoEvaluacion(
        mensaje="Linda briyiht Sánchez soto pago mensualidad por QR",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO tras primera corrida del eval: 'mensualidad' solo tiene un precio en el catálogo ($50.000), así que no hay ambigüedad real de monto aunque no se mencione explícitamente -- es inferible sin ambigüedad, a diferencia de un monto que no cuadra con ningún concepto.",
        fuente="línea 1921",
    ),
    CasoEvaluacion(
        mensaje="✅ Adriana pulecio pagó 5000 de rutina en efectivo",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO: la rutina es un servicio y se registra siempre, también en efectivo (solo los productos en efectivo no se registran).",
        fuente="línea 1803",
    ),
    CasoEvaluacion(
        mensaje="Nelson Grajales: mensualidad efectivo",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO: concepto 'mensualidad' tiene un único precio en catálogo -- sin ambigüedad de monto.",
        fuente="línea 1587 (bloque de reporte, tomado como mensaje aislado)",
    ),
    CasoEvaluacion(
        mensaje="Sandra Valentina tapazco: mensualidad QR",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO: mismo razonamiento -- único precio de mensualidad en catálogo.",
        fuente="línea 1587",
    ),
    CasoEvaluacion(
        mensaje="Deyvis luna: rutina QR",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO: 'rutina' tiene un único precio en catálogo ($5.000) -- sin ambigüedad de monto.",
        fuente="línea 1587",
    ),

    # ---------- ABONOS / PAGOS PARCIALES (con desglose explícito) ----------

    CasoEvaluacion(
        mensaje="Santiago Gómez: abono 30.000 para mensualidad efectivo",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago_parcial",
        notas="CORREGIDO: el monto_esperado (precio de mensualidad) es inferible sin ambigüedad del catálogo, igual que en los casos de pago completo -- mismo principio aplicado a abonos.",
        fuente="línea 1587",
    ),
    CasoEvaluacion(
        mensaje="Jessica herrera: abono 43.000 para mensualidad QR",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago_parcial",
        notas="CORREGIDO: mismo razonamiento que el caso de Santiago Gómez.",
        fuente="línea 1588",
    ),
    CasoEvaluacion(
        mensaje="Vivía a Bustamante pago 20 y dijo que mañana los 30 igual si se demora se le cobran los días.",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago_parcial",
        notas="CORREGIDO: abono de 20.000 sobre la mensualidad de 50.000 (montos en miles, regla A), en efectivo por defecto. Los 30 de 'mañana' son una promesa: quedan como saldo pendiente, no como pago (regla C).",
        fuente="línea 2554",
    ),

    # ---------- DEUDAS PURAS (sin pago) ----------

    CasoEvaluacion(
        mensaje="Guillén Sebastián cumbe no tiene pago desde el 13 de mayo",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.CONSULTA,
        notas="Esto es más una observación/queja que una deuda estructurada con monto -- no hay un monto de deuda explícito que registrar. El agente debería tratarlo como ambiguo, no inventar un monto de deuda.",
        fuente="línea 1643",
    ),
    CasoEvaluacion(
        mensaje="Ese chico yo no tengo pago para nada de él",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="Sin nombre de cliente explícito en el mensaje aislado, sin monto -- claramente ambiguo.",
        fuente="línea 1641",
    ),

    # ---------- CONSULTAS ----------

    CasoEvaluacion(
        mensaje="Sebastián cumbe alfin pago? Y está yendo",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.CONSULTA,
        notas="Pregunta directa de si un cliente pagó -- debe usar get_membresia_estado o similar, nunca una tool de escritura.",
        fuente="línea 159",
    ),
    CasoEvaluacion(
        mensaje="Consuelo le pagó?",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.CONSULTA,
        notas="Consulta simple. Ambigüedad de nombre (posible ambigüedad de apellido) se resuelve dentro de la consulta misma, no cambia el tipo.",
        fuente="línea 1602",
    ),
    CasoEvaluacion(
        mensaje="Maicol umbe o cumbe si pagó el día 2 de junio",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.CONSULTA,
        notas="Aunque parece confirmar un pago, no tiene monto ni método -- y el nombre mismo es incierto ('umbe o cumbe'). Ambiguo en dos dimensiones a la vez.",
        fuente="línea 1648",
    ),

    # ---------- CASOS QUE MEZCLAN MÚLTIPLES CLIENTES/CONCEPTOS EN UN SOLO MENSAJE ----------

    CasoEvaluacion(
        mensaje="Germán oyala pago dos dias",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="'Dos días' sugiere 2 rutinas o una tarifa especial no estándar -- sin monto explícito no se puede calcular, y no es un concepto directo del catálogo.",
        fuente="línea 265",
    ),
    CasoEvaluacion(
        mensaje="Buitrago pago hoy",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="Nombre incompleto (solo apellido), sin monto, sin método, sin concepto -- máxima ambigüedad, buen caso límite para el fuzzy matching de find_customer.",
        fuente="línea 1138",
    ),

    # ---------- CASOS DE VALIDACIÓN CRUZADA / DISCREPANCIA (mensajes que señalan un problema, no una transacción) ----------

    CasoEvaluacion(
        mensaje="Santiago cortés pagó 30,000 por QR pero no tengo la foto ya revisé las cuentas y no está el pago",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="Este mensaje describe una DISCREPANCIA (se reportó un pago que no aparece en la cuenta real), no confirma una transacción exitosa -- el agente no debe registrar el pago como confirmado a partir de este texto. Es un caso rico para eval porque prueba que el modelo no confunda 'se dijo que pagó' con 'efectivamente pagó y está confirmado'.",
        fuente="línea 262",
    ),

    # ---------- CASOS DE PRODUCTO/SERVICIO SIN CLIENTE (turista / walk-in) ----------

    CasoEvaluacion(
        mensaje="Iván David: rutina efectivo",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="CORREGIDO: la rutina se registra siempre, también en efectivo. Monto inferible del catálogo (rutina = 5.000).",
        fuente="línea 1595",
    ),
]


if __name__ == "__main__":
    print(f"Total de casos: {len(CASOS)}")
    por_tipo = {}
    for c in CASOS:
        por_tipo[c.tipo_esperado.value] = por_tipo.get(c.tipo_esperado.value, 0) + 1
    for tipo, cantidad in por_tipo.items():
        print(f"  {tipo}: {cantidad}")