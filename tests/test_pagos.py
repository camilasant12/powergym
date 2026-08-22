# tests/test_pagos.py
from decimal import Decimal
from App.models import Cliente, ProductoServicio, MetodoPago, TipoLineaPago, TipoProductoServicio, EstadoPago
from App.services.pagos import register_payment


def test_register_payment_compuesto(db):
    cliente = Cliente(nombre="María Test")
    db.add(cliente)
    producto = ProductoServicio(nombre="agua", precio_referencia=Decimal("5000"), tipo=TipoProductoServicio.PRODUCTO)
    db.add(producto)
    db.commit()
    db.refresh(cliente)
    db.refresh(producto)

    pago = register_payment(
        db=db,
        cliente_id=cliente.id,
        monto_total=Decimal("55000"),
        metodo_pago=MetodoPago.TRANSFERENCIA,
        lineas=[
            {"tipo": TipoLineaPago.MEMBERSHIP_PAYMENT, "monto": Decimal("50000")},
            {"tipo": TipoLineaPago.PRODUCT_SALE, "monto": Decimal("5000"), "producto_servicio_id": producto.id},
        ],
        reportado_por="Nana",
        mensaje_original="Pago de 55 mil, 50 de mensualidad y 5 de agua",
    )

    assert pago.estado == EstadoPago.CONFIRMADO
    assert len(pago.lineas) == 2


def test_register_payment_monto_no_cuadra(db):
    """Si las líneas no suman el total, debe quedar PENDIENTE_ACLARACION, no fallar ni asumir."""
    cliente = Cliente(nombre="Juan Test")
    db.add(cliente)
    db.commit()
    db.refresh(cliente)

    pago = register_payment(
        db=db,
        cliente_id=cliente.id,
        monto_total=Decimal("55000"),
        metodo_pago=MetodoPago.NEQUI,
        lineas=[
            {"tipo": TipoLineaPago.MEMBERSHIP_PAYMENT, "monto": Decimal("50000")},
            # falta la línea de los 5000 -- esto es justo el caso que debe marcarse pendiente
        ],
        reportado_por="Guillén",
        mensaje_original="Juan pagó 55 mil",
    )

    assert pago.estado == EstadoPago.PENDIENTE_ACLARACION