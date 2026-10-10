# tests/test_agente_tools.py
"""
Ejecución de las tools de escritura con los argumentos tal como los manda el
agente (lo que queda guardado en AccionPendiente y se ejecuta al confirmar).
"""
from decimal import Decimal
from app.models.models import (
    Cliente, ProductoServicio, TipoProductoServicio, TipoMembresia, TipoMembresiaEnum,
    Pago, TipoPago, EstadoPago, EstadoMembresia, Membresia,
)
from app.services.agente_tools import ejecutar_tool


def _catalogo(db):
    cliente = Cliente(nombre="Laura Test")
    mensualidad = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    agua = ProductoServicio(nombre="agua", precio_referencia=Decimal("500"), tipo=TipoProductoServicio.PRODUCTO)
    db.add_all([cliente, mensualidad, agua])
    db.commit()
    return cliente, mensualidad, agua


def test_registrar_pago_con_tipos_del_agente(db):
    cliente, mensualidad, agua = _catalogo(db)

    # mismo formato que el agente: tipos de la tool y montos como int/float
    resultado = ejecutar_tool(db, "registrar_pago", {
        "cliente_id": cliente.id,
        "monto_total": 51000,
        "metodo_pago": "EFECTIVO",
        "lineas": [
            {"tipo": "MEMBERSHIP_PAYMENT", "monto": 50000, "tipo_membresia_id": mensualidad.id},
            {"tipo": "PRODUCT_SALE", "monto": 1000.0, "producto_servicio_id": agua.id},
        ],
        "reportado_por": "Mami",
    }, mensaje_original="Laura pagó mensualidad y 2 aguas")

    assert resultado["estado"] == EstadoPago.CONFIRMADO.value
    pago = db.get(Pago, resultado["pago_id"])
    assert sorted(l.tipo for l in pago.lineas) == sorted([TipoPago.GYM, TipoPago.PRODUCTO])

    # la línea de membresía debe activar la membresía del cliente
    membresia = db.query(Membresia).filter_by(cliente_id=cliente.id).one()
    assert membresia.estado == EstadoMembresia.ACTIVA


def test_registrar_pago_parcial_con_argumentos_del_agente(db):
    cliente, mensualidad, _ = _catalogo(db)

    resultado = ejecutar_tool(db, "registrar_pago_parcial", {
        "cliente_id": cliente.id,
        "monto_pagado": 20000,
        "monto_esperado": 50000,
        "tipo_membresia_id": mensualidad.id,
        "metodo_pago": "EFECTIVO",
        "reportado_por": "Guillén",
    }, mensaje_original="pagó 20 y mañana los 30")

    pago = db.get(Pago, resultado["pago_id"])
    assert pago.lineas[0].tipo == TipoPago.GYM
