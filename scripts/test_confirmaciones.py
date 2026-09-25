
# scripts/test_confirmacion.py
from app.database import SessionLocal
from app.services.agente import procesar_mensaje_con_agente
from app.services.agente_tools import formatear_confirmacion
from app.services.confirmaciones import guardar_accion_pendiente, procesar_respuesta_confirmacion

db = SessionLocal()
telefono_prueba = "573000000000"

resultado = procesar_mensaje_con_agente(db, "María pagó 70 mil de mensualidad por nequi", reportado_por="Guillén")
print("Paso 1:", resultado)

if resultado["tipo"] == "accion_pendiente_confirmacion":
    datos = resultado["contenido"]
    guardar_accion_pendiente(db, telefono=telefono_prueba, tool=datos["tool"],
                              argumentos=datos["argumentos"], mensaje_original=datos["mensaje_original"],
                              reportado_por=datos["reportado_por"])
    print("Paso 2 (mensaje al usuario):", formatear_confirmacion(datos["tool"], datos["argumentos"]))

    resultado_confirmacion = procesar_respuesta_confirmacion(db, telefono_prueba, "sí")
    print("Paso 3:", resultado_confirmacion)

db.close()