"""
Chat de consola con el bot, sin WhatsApp. Los mensajes entran por el mismo webhook que usa el
gateway, así que pasa por todo el flujo real (agente, confirmaciones, anulaciones) y escribe
donde diga GYM_BACKEND (local o supabase).

    python -m scripts.chat_prueba                # escribe como el primer número admin del .env
    python -m scripts.chat_prueba 573002222222   # escribe como ese número (debe estar autorizado)

Escribe como lo harías en el grupo: «Camilo Prueba pagó mensualidad en efectivo», luego «sí»
para confirmar, «anular P84», «reporte», «quien debe». Salir: Ctrl+C o línea vacía.
Usa la API real de Claude (gasta unos centavos) y avisa arriba con qué base está escribiendo.
"""
import os
import sys
import time

from dotenv import load_dotenv

load_dotenv()

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import gym  # noqa: E402

cliente = TestClient(app)


def telefono_por_defecto() -> str:
    admins = [n.strip() for n in os.getenv("WHATSAPP_ADMINS", "").split(",") if n.strip()]
    permitidos = [n.strip() for n in os.getenv("WHATSAPP_ALLOWED_NUMBERS", "").split(",") if n.strip()]
    elegido = (admins or permitidos or [""])[0]
    if not elegido:
        sys.exit("Define WHATSAPP_ADMINS o WHATSAPP_ALLOWED_NUMBERS en el .env, o pasa un número.")
    return elegido


tel = sys.argv[1] if len(sys.argv) > 1 else telefono_por_defecto()
base = "SUPABASE" if gym.usar_supabase() else "BASE LOCAL"
print(f"Escribiendo como {tel} · datos en: {base}\n(línea vacía para salir)\n")

while True:
    try:
        texto = input("tú > ").strip()
    except (KeyboardInterrupt, EOFError):
        break
    if not texto:
        break
    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "from": tel, "type": "text", "timestamp": str(int(time.time())),
        "id": f"chat-prueba-{time.time_ns()}", "text": {"body": texto},
    }]}}]}]}
    r = cliente.post("/webhook", json=payload)
    if r.status_code >= 400:
        print(f"  ✗ error {r.status_code}: {r.text[:300]}\n")
        continue
    data = r.json()
    print(f"bot > {data.get('mensaje_bot') or data.get('respuesta') or data}\n")
