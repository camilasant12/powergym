"""
Prueba de humo del bot contra TU Supabase (local o la nube). Crea un cliente de prueba,
le registra una mensualidad, una deuda, consulta todo y anula el pago.

Uso (desde la raíz del repo, con SUPABASE_URL y SUPABASE_SECRET_KEY en el .env o exportadas):
    GYM_BACKEND=supabase python scripts/probar_supabase.py

Requiere que en Supabase existan los planes con slug mensualidad/quincena/semana (migración 42
los lee así) y al menos un producto.
"""
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
os.environ["GYM_BACKEND"] = "supabase"

from app.models.models import MetodoPago, TipoPago  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.services import gym  # noqa: E402

db = SessionLocal()  # las dudas del reporte siguen en la base local del bot


def paso(texto):
    print(f"\n▶ {texto}")


cat = gym.catalogo(None)
paso("Catálogo")
for m in cat["membresias"]:
    print(f"  membresía {m['id']}: {m['nombre']} ({m['dias']} días) ${m['precio']}")
for p in cat["productos"]:
    print(f"  producto  {p['id']}: {p['nombre']} ${p['precio']}")
if not cat["membresias"]:
    sys.exit("✗ No hay planes con precio. Crea mensualidad/quincena/semana (con slug) en el panel.")

plan = cat["membresias"][0]
nombre = f"Cliente Humo {int(time.time())}"

paso(f"Registrar {plan['nombre']} para un cliente nuevo ({nombre})")
pago = gym.registrar_pago(None, None, plan["precio"], MetodoPago.NEQUI,
                          [{"tipo": TipoPago.GYM, "monto": plan["precio"], "tipo_membresia_id": plan["id"]}],
                          "Prueba", "prueba de humo", cliente_nombre=nombre)
print(f"  pago P{pago.id} ({pago.estado.value})")

cliente = gym.buscar_cliente(None, nombre)[0]
paso("Estado de membresía"); print(" ", gym.get_membresia_estado(None, cliente.id))

paso("Deuda de $5.000"); print("  deuda", gym.registrar_deuda(None, cliente.id, Decimal("5000"), "Prueba", "deuda de humo", concepto="agua").id)
print("  saldo:", gym.get_customer_balance(None, cliente.id))
print("  deudores:", [d["cliente_nombre"] for d in gym.listar_clientes_con_deudas(None)][:5])

paso("Cierre del día"); print(" ", gym.get_cierre_diario(None))
paso("Reporte del día")
from app.services.reportes import generar_reporte_dia  # noqa: E402
print(generar_reporte_dia(db))

paso(f"Anular P{pago.id}")
print(" ", gym.anular(None, pago.id, "Prueba", "fin de la prueba de humo"))
print("\n✓ Todo respondió. Abre el panel: el cliente aparece con su pago anulado en el historial.")
