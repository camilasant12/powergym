# scripts/seed_tipos_membresia.py
from decimal import Decimal
from app.database import SessionLocal
from app.models.models import TipoMembresia, TipoMembresiaEnum

db = SessionLocal()

tipos = [
    (TipoMembresiaEnum.MENSUALIDAD, 30, Decimal("50000")),
    (TipoMembresiaEnum.QUINCENA, 15, Decimal("28000")),
    (TipoMembresiaEnum.SEMANA, 7, Decimal("18000")),
]

for nombre, dias, precio in tipos:
    existe = db.query(TipoMembresia).filter_by(nombre=nombre).first()
    if not existe:
        db.add(TipoMembresia(nombre=nombre, dias=dias, precio_referencia=precio))

db.commit()
db.close()
print("Tipos de membresía creados.")