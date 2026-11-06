# scripts/seed_datos_reales.py
"""
Seed de datos REALES extraídos del export de WhatsApp de Power Gym.
Precios confirmados por menciones explícitas en el chat (ver comentarios).
Nombres de clientes tomados tal cual aparecen mencionados en los reportes
de Guillén/Mami/Nana -- útiles para probar el agente y el set de evaluación
(evals/casos_evaluacion.py) contra datos que reflejan el negocio real.

Corre con: python -m scripts.seed_datos_reales
Es idempotente -- si ya existe un registro con el mismo nombre, no lo duplica.
"""
from decimal import Decimal
from app.database import SessionLocal
from app.models.models import (
    TipoMembresia, TipoMembresiaEnum,
    ProductoServicio, TipoProductoServicio,
    Cliente,
)

db = SessionLocal()


# ---------- Catálogo de productos/servicios ----------
PRODUCTOS_SERVICIOS = [
    # nombre, precio, tipo -- precios confirmados en el chat (ver notas)
    ("rutina", Decimal("5000"), TipoProductoServicio.SERVICIO),    # decenas de menciones consistentes
    ("agua", Decimal("500"), TipoProductoServicio.PRODUCTO),        # línea 3015: 188 aguas = $94.000
    ("gatorade", Decimal("2500"), TipoProductoServicio.PRODUCTO),   # línea 298: "1 Gatorade QR 2500"
    ("speed", Decimal("2500"), TipoProductoServicio.PRODUCTO),      # línea 459: "speed en lata vale 2500"
    # Los siguientes dos aparecen mencionados varias veces (líneas 238, 280, 282, etc.)
    # pero NO encontré un precio explícito en el chat -- precio placeholder,
    # CONFIRMAR con el precio real antes de usar en producción.
    ("squash", Decimal("2500"), TipoProductoServicio.PRODUCTO),     # ⚠️ precio estimado, no confirmado
    ("gatorlite", Decimal("2500"), TipoProductoServicio.PRODUCTO),  # ⚠️ precio estimado, no confirmado
]

for nombre, precio, tipo in PRODUCTOS_SERVICIOS:
    existe = db.query(ProductoServicio).filter_by(nombre=nombre).first()
    if not existe:
        db.add(ProductoServicio(nombre=nombre, precio_referencia=precio, tipo=tipo))
        print(f"  + producto_servicio: {nombre} (${precio}, {tipo.value})")

db.commit()

# ---------- Clientes reales mencionados en el chat ----------
# Nombres tal cual aparecen en los reportes de Guillén/Mami/Nana.
# Incluye deliberadamente los nombres usados en evals/casos_evaluacion.py
# para que el set de evaluación encuentre clientes reales, no listas vacías.
# Sin teléfono -- no estaba disponible en el texto del chat.
CLIENTES = [
    "Daniel Luna",
    "Alexandra",
    "Linda Briyith Sánchez Soto",
    "Adriana Pulecio",
    "Nelson Grajales",
    "Sandra Valentina Tapazco",
    "Deyvis Luna",
    "Santiago Gómez",
    "Jessica Herrera",
    "Karol Viviana Bustamante",
    "Sebastián Cumbe",
    "Maicol Cumbe",
    "Buitrago",
    "Santiago Cortés",
    "Iván David",
    # algunos adicionales del chat, para variedad y casos futuros de eval
    "Diana Núñez",
    "Santiago Afanador",
    "Michell Rubio",
    "Consuelo Ramírez",
    "Sofía Herrera",
    "Viviana Oviedo",
    "Tomas García",
    "Nidia Gómez",
    "Angélica María Camacho",
    "Mario Gómez",
    "Natalia Silva",
    "Banny Córdoba",
    "María Martinez",
    "Laura Juliana Trujillo",
    "Edwin Arias Marín",
    "David Toledo",
    # clientes de prueba que usa evals/casos_clientes_lotes.py
    "Camilo Prueba Nuevo",
    "Laura Prueba Nueva",
]

for nombre in CLIENTES:
    existe = db.query(Cliente).filter_by(nombre=nombre).first()
    if not existe:
        db.add(Cliente(nombre=nombre))
        print(f"  + cliente: {nombre}")

db.commit()
db.close()

print("\nSeed completo.")