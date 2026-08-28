# tests/test_pagos.py
from decimal import Decimal
from App.models.models import Cliente, ProductoServicio, MetodoPago, TipoPago, TipoProductoServicio, EstadoPago, TipoMembresia, TipoMembresiaEnum
from App.services.pagos import registrar_pago


def test_register_payment_compuesto(db):
    cliente = Cliente(nombre="María Test")
    db.add(cliente)

    producto = ProductoServicio(nombre="agua", precio_referencia=Decimal("5000"), tipo=TipoProductoServicio.PRODUCTO)
    db.add(producto)

    mensualidad_membresia = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad_membresia)
    db.commit()

    db.refresh(mensualidad_membresia)
    db.refresh(cliente)
    db.refresh(producto)

 
    pago = registrar_pago(
        db=db,
        cliente_id=cliente.id,
        monto_total=Decimal("55000"),
        metodo_pago=MetodoPago.TRANSFERENCIA,
        lineas=[
            {"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": mensualidad_membresia.id},
            {"tipo": TipoPago.PRODUCTO, "monto": Decimal("5000"), "producto_servicio_id": producto.id},
        ],
        reportado_por="Nana",
        mensaje_original="Pago de 55 mil, 50 de mensualidad y 5 de agua",
    )

    assert pago.estado == EstadoPago.CONFIRMADO
    assert len(pago.lineas) == 2
    assert pago.monto_total == Decimal("55000")
    assert pago.metodo_pago == MetodoPago.TRANSFERENCIA

    assert pago.lineas[0].tipo == TipoPago.GYM
    assert pago.lineas[0].monto == Decimal("50000")

    assert pago.lineas[1].tipo == TipoPago.PRODUCTO
    assert pago.lineas[1].monto == Decimal("5000")
    assert pago.lineas[1].producto_servicio_id == producto.id


def test_register_payment_monto_no_cuadra(db):
    """Si las líneas no suman el total, debe quedar PENDIENTE_ACLARACION, no fallar ni asumir."""
    cliente = Cliente(nombre="Juan Test")
    mensualidad_membresia = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad_membresia)
    db.add(cliente)
    db.commit()
    db.refresh(cliente)
    db.refresh(mensualidad_membresia)

    pago = registrar_pago(
        db=db,
        cliente_id=cliente.id,
        monto_total=Decimal("55000"),
        metodo_pago=MetodoPago.NEQUI,
        lineas=[
            {"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": mensualidad_membresia.id},
            # falta la línea de los 5000 -- esto es justo el caso que debe marcarse pendiente
        ],
        reportado_por="Guillén",
        mensaje_original="Juan pagó 55 mil",
    )

    assert pago.estado == EstadoPago.PENDIENTE_ACLARACION

def test_registro_producto_servicio(db):
    """Se puede registrar un pago de un producto/servicio sin membresía."""
    cliente = Cliente(nombre="Pedro Test")
    db.add(cliente)

    producto = ProductoServicio(nombre="agua", precio_referencia=Decimal("5000"), tipo=TipoProductoServicio.PRODUCTO)
    db.add(producto)
    db.commit()

    db.refresh(cliente)
    db.refresh(producto)

    pago = registrar_pago(
        db=db,
        cliente_id=cliente.id,
        monto_total=Decimal("5000"),
        metodo_pago=MetodoPago.TRANSFERENCIA,
        lineas=[
            {"tipo": TipoPago.PRODUCTO, "monto": Decimal("5000"), "producto_servicio_id": producto.id}
        ],
        reportado_por="Nana",
        mensaje_original="Pago de 5 mil por agua",
    )           
    assert pago.estado == EstadoPago.CONFIRMADO
    assert len(pago.lineas) == 1
    assert pago.lineas[0].tipo == TipoPago.PRODUCTO
    assert pago.lineas[0].monto == Decimal("5000")