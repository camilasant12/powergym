from decimal import Decimal
from App.database import SessionLocal
from App.models.models import Cliente, ProductoServicio, MetodoPago, TipoPago, TipoProductoServicio
from App.services.pagos import register_payment
from App.services.clientes import create_customer, find_customer

db = SessionLocal()


# caso normal: cliente nuevo, sin duplicados
cliente = create_customer(db, nombre="Santiago Afanador", telefono="3123511268")
print(f"Cliente creado: id={cliente.id}, nombre={cliente.nombre}")

# caso de duplicado: debería lanzar ValueError
try:
    create_customer(db, nombre="Santiago Afanadr")  # typo intencional, similar al de arriba
except ValueError as e:
    print(f"Correctamente bloqueado: {e}")

# 1. Seed mínimo: crea un cliente y un producto de prueba si no existen
cliente = db.query(Cliente).filter_by(nombre="María Test").first()
if not cliente:
    cliente = Cliente(nombre="María Test", telefono="3001234567")
    db.add(cliente)
    db.commit()
    db.refresh(cliente)

producto_agua = db.query(ProductoServicio).filter_by(nombre="agua").first()
if not producto_agua:
    producto_agua = ProductoServicio(
        nombre="agua", precio_referencia=Decimal("5000"), tipo=TipoProductoServicio.PRODUCTO
    )
    db.add(producto_agua)
    db.commit()
    db.refresh(producto_agua)

# 2. La prueba real: el caso de los 55 mil
pago = register_payment(
    db=db,
    cliente_id=cliente.id,
    monto_total=Decimal("55000"),
    metodo_pago=MetodoPago.TRANSFERENCIA,
    lineas=[
        {"tipo": TipoPago.GYM, "monto": Decimal("50000")},
        {"tipo": TipoPago.PRODUCTO, "monto": Decimal("5000"), "producto_servicio_id": producto_agua.id},
    ],
    reportado_por="Nana",
    mensaje_original="Pago de 55 mil, 50 de mensualidad y 5 de agua",
)

print(f"Pago creado: id={pago.id}, estado={pago.estado}, monto_total={pago.monto_total}")
print(f"Líneas: {len(pago.lineas)}")
for linea in pago.lineas:
    print(f"  - {linea.tipo}: {linea.monto}")

db.close()