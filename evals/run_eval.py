# evals/run_eval.py
from app.database import SessionLocal
from app.services.agente import procesar_mensaje_con_agente
from evals.casos_evaluacion import CASOS

db = SessionLocal()

aciertos = 0
fallos = []

for caso in CASOS:  
    resultado = procesar_mensaje_con_agente(db, caso.mensaje, reportado_por=caso.reportado_por)
    tipo_obtenido = resultado["tipo"]

    acierto_tipo = tipo_obtenido == caso.tipo_esperado.value

    if caso.tipo_esperado == "accion_pendiente_confirmacion" and acierto_tipo:
        tool_obtenida = resultado["contenido"]["tool"]
        acierto_tool = tool_obtenida == caso.tool_esperada
    else:
        acierto_tool = True  # no aplica

    if acierto_tipo and acierto_tool:
        aciertos += 1
    else:
        fallos.append({
            "mensaje": caso.mensaje,
            "esperado": caso.tipo_esperado.value,
            "obtenido": tipo_obtenido,
            "detalle": resultado["contenido"],
        })

total = len(CASOS)
print(f"\n=== RESULTADO: {aciertos}/{total} ({aciertos/total*100:.1f}%) ===\n")

if fallos:
    print("--- CASOS FALLIDOS ---")
    for f in fallos:
        print(f"\nMensaje: \"{f['mensaje']}\"")
        print(f"Esperado: {f['esperado']} | Obtenido: {f['obtenido']}")
        print(f"Detalle: {f['detalle']}")

db.close()