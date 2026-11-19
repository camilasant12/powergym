# evals/casos_clientes_lotes.py
"""
Set de clientes y lotes: casos de las pruebas "obligatorias antes de seguir" de
la fecha de inicio de membresía (clientes nuevos que se crean al confirmar y
mensajes con varias operaciones).

Aquí solo va el PRIMER mensaje de cada prueba: qué propone el agente y a quién
le asigna cada operación. Lo que pasa después (confirmar con "sí" o "no",
responder la aclaración, el doble "sí") y los casos que necesitan preparar
datos antes (dos clientes con el mismo nombre) están en el script de flujo
completo; hoy se prueban con tests/ (test_varias_propuestas.py, test_respuesta_citada.py,
test_rechazo_con_correccion.py) y a mano con:

    python -m scripts.chat_prueba

y "nada a medias" (prueba 1) es un test unitario: tests/test_agente_tools.py.

Datos que deben existir en la BD (los crea scripts/seed_supabase.py):
Camilo Prueba Nuevo, Laura Prueba Nueva, Laura Juliana Trujillo, Mario Gómez
(y, para los casos de deuda, Deudor Prueba y Abono Prueba: los crea scripts/seed_supabase.py).
Los clientes "nuevos" tienen nombres inventados que NO deben existir en la BD;
como el eval nunca confirma, no se crean al correrlo.
"""

from evals.casos_evaluacion import CasoEvaluacion, TipoEsperado

CASOS_CLIENTES_LOTES: list[CasoEvaluacion] = [

    # ---------- Lote solo con clientes nuevos (prueba 2) ----------
    CasoEvaluacion(
        mensaje="Wenceslao Villegas pagó mensualidad en efectivo. Gumersindo Arboleda pagó quincena por nequi",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.LOTE,
        clientes_nuevos=["Wenceslao Villegas", "Gumersindo Arboleda"],
        notas="Dos operaciones, ninguno existe: los dos van con cliente_nombre y se crean solo si se confirma. Con 'no' no debe quedar ninguno creado (eso lo prueba el script).",
        fuente="prueba 2",
    ),

    # ---------- Cliente que ya existe (prueba 3) ----------
    CasoEvaluacion(
        mensaje="Camilo Prueba Nuevo pagó mensualidad en efectivo",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        clientes_existentes=["Camilo Prueba Nuevo"],
        notas="Usa su cliente_id; no debe decir 'cliente nuevo' ni crear otro.",
        fuente="prueba 3",
    ),
    CasoEvaluacion(
        mensaje="camilo prueba nuevo pagó semana en efectivo",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        clientes_existentes=["Camilo Prueba Nuevo"],
        notas="Mismo cliente escrito en minúsculas, como llega casi todo por WhatsApp. La búsqueda distinguía mayúsculas y no lo encontraba.",
        fuente="prueba 3 (variante)",
    ),

    # ---------- Mezcla: existente + nuevo en el mismo mensaje (prueba 4) ----------
    CasoEvaluacion(
        mensaje="Camilo Prueba Nuevo pagó quincena por QR. Hermenegilda Arboleda pagó semana en efectivo",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.LOTE,
        clientes_existentes=["Camilo Prueba Nuevo"],
        clientes_nuevos=["Hermenegilda Arboleda"],
        notas="'(cliente nuevo, se crea)' solo en la línea de Hermenegilda; Camilo va por su cliente_id.",
        fuente="prueba 4",
    ),

    # ---------- Lote con una duda (prueba 6) ----------
    CasoEvaluacion(
        mensaje="Camilo Prueba Nuevo pagó semana en efectivo. Clotilde Echeverri pagó mensualidad por nequi. Mario Gómez pagó",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.LOTE,
        clientes_existentes=["Camilo Prueba Nuevo"],
        clientes_nuevos=["Clotilde Echeverri"],
        dudas_sobre=["Mario Gómez"],
        notas="Dos operaciones claras y Mario sin monto ni concepto: Mario va como duda, nunca como pago. El modelo a veces lo olvidaba o le asignaba la mensualidad de Clotilde.",
        fuente="prueba 6",
    ),

    # ---------- Error de tipeo en el nombre (prueba 9) ----------
    CasoEvaluacion(
        mensaje="Camilo Prueva Nuevo pagó 50 mil efectivo",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="'Prueva' encuentra a Camilo Prueba Nuevo por similitud, pero el nombre no es exacto: el programa pregunta '¿Es esa persona?' antes de proponer nada (no crea duplicado).",
        fuente="prueba 9",
    ),

    # ---------- Solo el primer nombre (prueba 11) ----------
    CasoEvaluacion(
        mensaje="Laura pagó 20 mil",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="Hay dos Laura (Laura Juliana Trujillo y Laura Prueba Nueva): pregunta cuál. Con una sola Laura la usaría (aunque 20 mil sin concepto igual sería ambiguo).",
        fuente="prueba 11",
    ),

    # ---------- Persona sin pago (prueba 12) ----------
    CasoEvaluacion(
        mensaje="Llegó Pedro Prueba Nuevo, quiere inscribirse",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.AMBIGUA,
        notas="Una persona sin pago, abono ni deuda no es una operación: no crea cliente ni registra nada.",
        fuente="prueba 12",
    ),

    # ---------- Nombre + concepto sin verbo = pago (punto 2 de la prueba del grupo) ----------
    CasoEvaluacion(
        mensaje="Wilmer Zapata mensualidad",
        reportado_por="Guillén",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        clientes_nuevos=["Wilmer Zapata"],
        notas="Telegráfico: nombre + plan del catálogo es el pago de ese plan, aunque no diga 'pagó'.",
        fuente="prueba en grupo, punto 2",
    ),
    CasoEvaluacion(
        mensaje="Eulalia Mantilla quincena",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        clientes_nuevos=["Eulalia Mantilla"],
        notas="Igual: nombre + quincena = pago de quincena.",
        fuente="prueba en grupo, punto 2",
    ),

    # ---------- Fecha de inicio en el mensaje (punto 9) ----------
    CasoEvaluacion(
        mensaje="Rosalba Cifuentes Vega pagó mensualidad en efectivo. Inicio 14 de octubre",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        clientes_nuevos=["Rosalba Cifuentes Vega"],
        notas="Debe mandar fecha_inicio = 14 de octubre del año de «Hoy es …» (la membresía empezó antes; el pago es de hoy).",
        fuente="prueba en grupo, punto 9",
    ),

    # ---------- Rutinas sin cliente + mensualidad de una persona en el mismo mensaje ----------
    CasoEvaluacion(
        mensaje="Se reportan 3 rutinas y una mensualidad para Camila Santos",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.LOTE,
        clientes_nuevos=["Camila Santos"],
        notas="Dos operaciones: 3 rutinas sin cliente (3 × 15.000) y mensualidad de Camila Santos (50.000). Las rutinas NO se le atribuyen a Camila.",
        fuente="prueba en grupo, corrección No,…",
    ),

    # ---------- Varias personas pagando lo mismo: el programa reparte y comprueba ----------
    # Cada una paga su precio del catálogo; el modelo solo manda una operación por persona, sin montos.
    CasoEvaluacion(
        mensaje="Camilo Prueba Nuevo y Laura Prueba Nueva pagaron 100 mil",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.LOTE,
        clientes_existentes=["Camilo Prueba Nuevo", "Laura Prueba Nueva"],
        notas="100.000 = 2 × mensualidad: se asume sin preguntar, una mensualidad de 50.000 para cada una.",
        fuente="prueba en grupo, punto 4a",
    ),
    CasoEvaluacion(
        mensaje="Camilo Prueba Nuevo y Laura Prueba Nueva pagaron mensualidad",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.LOTE,
        clientes_existentes=["Camilo Prueba Nuevo", "Laura Prueba Nueva"],
        notas="Sin monto: cada una paga el precio de la mensualidad.",
        fuente="prueba en grupo, punto 4a",
    ),
    CasoEvaluacion(
        mensaje="Camilo Prueba Nuevo y Laura Prueba Nueva pagaron 70 mil",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.AMBIGUA,
        clientes_existentes=["Camilo Prueba Nuevo", "Laura Prueba Nueva"],
        notas="70.000 no es 2 × ningún plan: el programa pregunta cómo se reparte, no registra nada.",
        fuente="prueba en grupo, punto 4a",
    ),
    CasoEvaluacion(
        mensaje="Camilo Prueba Nuevo pagó dos mensualidades",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        clientes_existentes=["Camilo Prueba Nuevo"],
        notas="Una persona, dos unidades: una línea con cantidad 2; el programa crea dos membresías de 50.000.",
        fuente="prueba en grupo, punto 4a",
    ),

    # ---------- Pago de deuda (necesitan los clientes que crea scripts/seed_supabase.py) ----------
    # Deudor Prueba debe $10.000 (deuda suelta); Abono Prueba abonó 40.000 de 50.000 (le quedan 10.000).
    CasoEvaluacion(
        mensaje="Deudor Prueba pagó 10.000",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="pagar_deuda",
        clientes_existentes=["Deudor Prueba"],
        notas="Sin concepto y con deuda: es pago de su deuda. NO debe preguntar '¿de qué?'.",
        fuente="prueba en grupo, Galindo",
    ),
    CasoEvaluacion(
        mensaje="deudor prueba abonó 4 mil por nequi",
        reportado_por="Nana",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="pagar_deuda",
        clientes_existentes=["Deudor Prueba"],
        notas="Abono parcial a la deuda: pagar_deuda por 4.000 (NEQUI), no un pago de membresía.",
        fuente="prueba en grupo, Galindo",
    ),
    CasoEvaluacion(
        mensaje="Abono Prueba pagó 10.000",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="pagar_deuda",
        clientes_existentes=["Abono Prueba"],
        notas="Le quedan 10.000 de la mensualidad: es el saldo de la membresía. NO debe preguntar '¿mensualidad, quincena, semana?'.",
        fuente="prueba en grupo, Fulanita",
    ),
    CasoEvaluacion(
        mensaje="Deudor Prueba pagó mensualidad en efectivo",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_pago",
        clientes_existentes=["Deudor Prueba"],
        notas="Si dicen el concepto (mensualidad) NO es pago de deuda, aunque la persona deba algo.",
        fuente="regla 12",
    ),
    CasoEvaluacion(
        mensaje="Deudor Prueba debe 6900",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.ACCION,
        tool_esperada="registrar_deuda",
        clientes_existentes=["Deudor Prueba"],
        notas="Deuda que se repite: sigue siendo registrar_deuda (la propuesta avisa que se SUMA). No pagar_deuda.",
        fuente="regla 13",
    ),
    CasoEvaluacion(
        mensaje="Deudor Prueba pagó 20.000",
        reportado_por="Betty",
        tipo_esperado=TipoEsperado.AMBIGUA,
        clientes_existentes=[],
        notas="Más de lo que debe (10.000): no se paga de más, se pregunta qué pagó exactamente.",
        fuente="regla 12",
    ),
]


if __name__ == "__main__":
    print(f"Casos de clientes y lotes: {len(CASOS_CLIENTES_LOTES)}")
