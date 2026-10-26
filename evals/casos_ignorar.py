# evals/casos_ignorar.py
"""
Set para la salida `ignorar`: charla de grupo donde el bot debe quedarse callado,
y casos "trampa" que SUENAN a charla pero traen un pago, una deuda o una consulta
y NO deben ignorarse (el error caro: perder un pago en silencio).
"""
from evals.casos_evaluacion import CasoEvaluacion, TipoEsperado

I = TipoEsperado.IGNORADO

CASOS_IGNORAR: list[CasoEvaluacion] = [
    # ---------- charla: debe ignorarse ----------
    CasoEvaluacion(mensaje="Buenos días", reportado_por="Guillén", tipo_esperado=I),
    CasoEvaluacion(mensaje="jajajaja", reportado_por="Nana", tipo_esperado=I),
    CasoEvaluacion(mensaje="Ok gracias", reportado_por="Mami", tipo_esperado=I),
    CasoEvaluacion(mensaje="👍", reportado_por="Guillén", tipo_esperado=I),
    CasoEvaluacion(mensaje="Hoy llego tarde, abre Nana", reportado_por="Guillén", tipo_esperado=I,
                   notas="Coordinación del equipo, nada que registrar."),
    CasoEvaluacion(mensaje="Mami, ¿me puedes llamar cuando salgas?", reportado_por="Guillén", tipo_esperado=I),
    CasoEvaluacion(mensaje="Feliz cumpleaños Nana!! 🎂🎉", reportado_por="Mami", tipo_esperado=I),
    CasoEvaluacion(mensaje="¿Vieron el partido de anoche?", reportado_por="Guillén", tipo_esperado=I,
                   notas="Tema ajeno al gimnasio."),
    CasoEvaluacion(mensaje="Ya llegué al gym", reportado_por="Nana", tipo_esperado=I),
    CasoEvaluacion(mensaje="Gracias Betty, buen fin de semana!", reportado_por="Guillén", tipo_esperado=I),
    CasoEvaluacion(
        mensaje=(
            'Mensaje original: "Camilo pagó"\n'
            'Pregunta que se hizo: "¿Cuánto pagó Camilo y por qué concepto?"\n'
            'Respuesta recibida: "jajaja ya voy para allá"'
        ),
        reportado_por="Guillén", tipo_esperado=I,
        notas="Respuesta sin relación con la aclaración pendiente: se ignora y la aclaración sigue abierta.",
    ),

    # ---------- trampas: suenan a charla pero NO se ignoran ----------
    CasoEvaluacion(mensaje="Buenas! Ah, ya pagó Mario", reportado_por="Guillén",
                   tipo_esperado=TipoEsperado.AMBIGUA,
                   notas="Saludo + pago sin monto ni concepto: hay que preguntar, no callar."),
    CasoEvaluacion(mensaje="jaja ojo que Pedro quedó debiendo", reportado_por="Nana",
                   tipo_esperado=TipoEsperado.AMBIGUA,
                   notas="Deuda mencionada en tono casual, sin monto."),
    CasoEvaluacion(mensaje="Chicas, ¿quién debe plata hoy?", reportado_por="Mami",
                   tipo_esperado=TipoEsperado.CONSULTA,
                   notas="Consulta de datos dicha en tono de charla."),
]
