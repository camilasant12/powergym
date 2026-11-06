# scripts/test_aclaracion.py
from app.database import SessionLocal
from app.services.agente import procesar_mensaje_con_agente, procesar_respuesta_aclaracion
from app.services.aclaraciones import guardar_aclaracion, hay_aclaracion_pendiente, resolver_aclaracion

db = SessionLocal()
telefono_prueba = "573000000001"  # distinto al que usaste antes, para no chocar con la acción pendiente de esa prueba

# Paso 1: mandamos un mensaje deliberadamente ambiguo
resultado = procesar_mensaje_con_agente(db, "María pagó", reportado_por="Guillén")
print("Paso 1 (debería ser ambigua):", resultado)

if resultado["tipo"] == "ambigua":
    aclaracion = guardar_aclaracion(
        db, telefono=telefono_prueba, mensaje_original="María pagó",
        pregunta_generada=resultado["contenido"], reportado_por="Guillén",
    )
    print("Paso 2 (guardada, id):", aclaracion.id)

    # Paso 3: simulamos que llega la respuesta de aclaración
    pendiente = hay_aclaracion_pendiente(db, telefono_prueba)
    print("Paso 3 (encontrada la pendiente):", pendiente.id if pendiente else None)

    resolver_aclaracion(db, pendiente.id, respuesta="80 mil por nequi")

    resultado_final = procesar_respuesta_aclaracion(
        db, pendiente, "80 mil por nequi", reportado_por="Guillén"
    )
    print("Paso 4 (resultado tras aclarar):", resultado_final)

db.close()