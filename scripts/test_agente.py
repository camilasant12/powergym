# scripts/test_agente.py
from app.database import SessionLocal
from app.services.agente import procesar_mensaje_con_agente

db = SessionLocal()

# Caso consulta
resultado = procesar_mensaje_con_agente(db, "¿quién debe?", reportado_por="Mami")
print(resultado)

# Caso comando claro
resultado = procesar_mensaje_con_agente(db, "María pagó 70 mil de mensualidad por nequi", reportado_por="Guillén")
print(resultado)

# Caso ambiguo
resultado = procesar_mensaje_con_agente(db, "María pagó", reportado_por="Guillén")
print(resultado)

db.close()