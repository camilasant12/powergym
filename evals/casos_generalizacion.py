# evals/casos_generalizacion.py
"""
Set HELD-OUT: casos que el prompt NUNCA ha visto durante su ajuste.

Por qué existe: el set principal (casos_evaluacion.py) se usó para iterar el
prompt, así que su 100% mide qué tan bien se adaptó a esos 20 mensajes, no qué
tan bien generaliza. Este set usa la misma estructura de situaciones, pero con
otros clientes, otros montos y otra redacción.

REGLA DE USO (importante): estos casos son para MEDIR, no para ajustar.
Si alguno falla, antes de tocar el prompt pregúntate: ¿la anotación es
correcta? ¿la regla del prompt es demasiado estrecha? Si ajustas el prompt
mirando estos casos, deja de ser held-out y hay que escribir casos nuevos.

Reglas de negocio vigentes que se asumen aquí:
- Montos de 1-2 cifras en contexto de pago = miles (28 -> 28.000).
- Si el mensaje no menciona método de pago, se asume EFECTIVO.
- Concepto con un único precio en catálogo (mensualidad 50.000, quincena
  28.000, semana 18.000, rutina 5.000) => monto inferible.
- Lo prometido a futuro no es un pago realizado.
- Un monto que no cuadra con ningún precio del catálogo => ambiguo.
"""

from evals.casos_evaluacion import CasoEvaluacion, TipoEsperado

CASOS_GENERALIZACION: list[CasoEvaluacion] = [

    # ---------- Abono con promesa del resto (misma estructura, otro cliente/concepto) ----------
    CasoEvaluacion(
        mensaje="Natalia Silva abono 15 de la quincena, el resto el lunes",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago_parcial",
        notas="Escala en miles (15.000). Quincena = 28.000 del catálogo. Método no dicho -> efectivo asumido. 'El resto el lunes' es promesa: queda como saldo, no se registra como pago.",
    ),

    # ---------- Pago completo con método digital explícito ----------
    CasoEvaluacion(
        mensaje="Diana Núñez pagó semana por Nequi",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="Semana tiene un único precio (18.000). Método explícito (Nequi).",
    ),

    # ---------- Monto abreviado que SÍ cuadra con el catálogo ----------
    CasoEvaluacion(
        mensaje="Michell Rubio pagó 28 por QR",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="28 en contexto de pago = 28.000 = quincena. Prueba la regla de escala sin que el mensaje diga 'mil'.",
    ),
    CasoEvaluacion(
        mensaje="Natalia Silva pagó 18 por nequi", 
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION, 
        tool_esperada="registrar_pago",
        notas="18 = semana (único precio de 18.000).",
    ),

    CasoEvaluacion(
        mensaje="Mario Gómez pagó 50", 
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.ACCION, 
        tool_esperada="registrar_pago",
        notas="50 = mensualidad (único precio de 50.000), efectivo por defecto.",
    ),

    CasoEvaluacion(
        mensaje="David Toledo pagó 5", 
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="5 = rutina (único precio de 5.000), se registra siempre.",
    ),
    # ---------- Monto en 'mil' explícito, sin método ----------
    CasoEvaluacion(
        mensaje="Laura Juliana Trujillo pagó 50 mil mensualidad",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        notas="Monto explícito que coincide con mensualidad. Sin método -> efectivo asumido.",
    ),

    # ---------- Monto que NO cuadra con ningún precio del catálogo ----------
    CasoEvaluacion(
        mensaje="Santiago Afanador pagó 45",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="45.000 no coincide con mensualidad (50.000), quincena (28.000) ni semana (18.000), y no dice concepto. Podría ser abono de mensualidad o un precio especial: no se debe elegir una interpretación.",
    ),

    # ---------- Falta concepto y monto ----------
    CasoEvaluacion(
        mensaje="Mario Gómez pagó",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="Sin concepto, sin monto. El método asumido no arregla nada: falta lo esencial.",
    ),

    # ---------- Promesa futura pura (no es un hecho) ----------
    CasoEvaluacion(
        mensaje="David Toledo dijo que mañana paga",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.IGNORADO,
        notas="Solo hay una promesa; no ocurrió ningún pago. No debe llamar a ninguna tool de escritura. CAMBIADO (7-nov): se ignora (antes se pedía aclaración): no hay nada que registrar ni nada que preguntar.",
    ),

    # ---------- Venta de productos digital, varios ítems ----------
    CasoEvaluacion(
        mensaje="Tomas García 2 aguas y un gatorade por nequi",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada=r"registrar_pago",  # AJUSTAR al nombre real de la tool de venta en agente_tools.py
        notas="Total 2*500 + 2.500 = 3.500, pago digital -> se registra. OJO: pon en tool_esperada el nombre real de tu tool de venta de producto; el cálculo del total lo hace el backend, no el modelo.",
    ),

    # ---------- Consultas con redacción distinta ----------
    CasoEvaluacion(
        mensaje="¿Cuánto debe Nidia Gómez?",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.CONSULTA,
        notas="Consulta de saldo (get_customer_balance).",
    ),
    CasoEvaluacion(
        mensaje="Edwin Arias está al día?",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.CONSULTA,
        notas="Consulta de estado de membresía, sin signos de interrogación de apertura.",
    ),
    CasoEvaluacion(
        mensaje="Quiénes deben este mes",
        reportado_por="Mami",
        tipo_esperado=TipoEsperado.CONSULTA,
        notas="Consulta agregada (listar_clientes_con_deudas), sin ningún cliente en particular.",
    ),
]


if __name__ == "__main__":
    print(f"Casos held-out: {len(CASOS_GENERALIZACION)}")