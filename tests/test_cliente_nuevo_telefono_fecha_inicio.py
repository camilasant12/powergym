"""Abono/deuda de un cliente nuevo (sin cliente_id), teléfono del mensaje y fecha de inicio de la membresía."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.models.models import (
    Cliente, Deuda, Membresia, Pago, ProductoServicio, TipoMembresia, TipoMembresiaEnum, TipoProductoServicio,
)
from app.services import fechas
from app.services.agente_tools import describir_accion, ejecutar_tool


@pytest.fixture
def catalogo(db):
    mensualidad = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    agua = ProductoServicio(nombre="agua", precio_referencia=Decimal("500"), tipo=TipoProductoServicio.PRODUCTO)
    db.add_all([mensualidad, agua])
    db.commit()
    return mensualidad, agua


def _pago(mensualidad, **extra):
    return {
        "cliente_nombre": "Natalia Osorio", "monto_total": 50000, "metodo_pago": "EFECTIVO",
        "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "monto": 50000, "tipo_membresia_id": mensualidad.id}],
        "reportado_por": "Betty", **extra,
    }


def test_abono_de_cliente_nuevo_no_exige_cliente_id(db, catalogo):
    """Error 5/8: llegaba solo cliente_nombre y fallaba por falta de cliente_id."""
    mensualidad, _ = catalogo
    r = ejecutar_tool(db, "registrar_pago_parcial", {
        "cliente_nombre": "Ana Nueva", "monto_pagado": 20000, "monto_esperado": 50000,
        "tipo_membresia_id": mensualidad.id, "metodo_pago": "EFECTIVO", "reportado_por": "Betty",
    }, mensaje_original="Ana Nueva abonó 20")
    assert db.get(Pago, r["pago_id"]).cliente_id == db.query(Cliente).filter_by(nombre="Ana Nueva").one().id
    assert db.query(Deuda).count() == 1


def test_deuda_de_cliente_nuevo_no_exige_cliente_id(db, catalogo):
    r = ejecutar_tool(db, "registrar_deuda", {
        "cliente_nombre": "Luis Nuevo", "monto": 10000, "reportado_por": "Betty",
    }, mensaje_original="Luis Nuevo queda debiendo 10")
    assert db.get(Deuda, r["deuda_id"]).cliente_id == db.query(Cliente).filter_by(nombre="Luis Nuevo").one().id


def test_el_telefono_del_mensaje_se_guarda_limpio_al_crear_el_cliente(db, catalogo):
    """8b: «3115917894» venía en el mensaje y se perdía."""
    mensualidad, _ = catalogo
    ejecutar_tool(db, "registrar_pago_parcial", {
        "cliente_nombre": "Ana Nueva", "telefono": "311 591-7894", "monto_pagado": 20000,
        "monto_esperado": 50000, "tipo_membresia_id": mensualidad.id, "metodo_pago": "EFECTIVO",
        "reportado_por": "Betty",
    }, mensaje_original="Ana Nueva 3115917894 abonó 20")
    assert db.query(Cliente).filter_by(nombre="Ana Nueva").one().telefono == "3115917894"


def test_un_telefono_corto_se_descarta(db, catalogo):
    mensualidad, _ = catalogo
    ejecutar_tool(db, "registrar_pago", _pago(mensualidad, telefono="123"), mensaje_original="m")
    assert db.query(Cliente).filter_by(nombre="Natalia Osorio").one().telefono is None


def test_pago_tardio_la_membresia_empieza_en_la_fecha_indicada_y_el_pago_es_de_hoy(db, catalogo):
    """9: «Inicio 14 de octubre» → la membresía arranca ese día; el pago sigue siendo del día del mensaje."""
    mensualidad, _ = catalogo
    inicio = fechas.hoy() - timedelta(days=10)
    r = ejecutar_tool(db, "registrar_pago", _pago(mensualidad, fecha_inicio=inicio.isoformat()),
                      mensaje_original="Natalia Osorio mensualidad. Inicio hace 10 días")
    m = db.query(Membresia).one()
    assert m.fecha_inicio == inicio and m.fecha_fin == inicio + timedelta(days=30)
    assert db.get(Pago, r["pago_id"]).timestamp.date() >= fechas.hoy() - timedelta(days=1)


def test_sin_fecha_inicio_la_membresia_empieza_hoy(db, catalogo):
    mensualidad, _ = catalogo
    ejecutar_tool(db, "registrar_pago", _pago(mensualidad), mensaje_original="m")
    assert db.query(Membresia).one().fecha_inicio == fechas.hoy()


def test_el_abono_tambien_acepta_fecha_inicio(db, catalogo):
    mensualidad, _ = catalogo
    inicio = fechas.hoy() - timedelta(days=5)
    ejecutar_tool(db, "registrar_pago_parcial", {
        "cliente_nombre": "Ana Nueva", "monto_pagado": 20000, "monto_esperado": 50000,
        "tipo_membresia_id": mensualidad.id, "metodo_pago": "EFECTIVO", "reportado_por": "Betty",
        "fecha_inicio": inicio.isoformat(),
    }, mensaje_original="m")
    assert db.query(Membresia).one().fecha_inicio == inicio


def test_fecha_inicio_futura_se_rechaza(db, catalogo):
    mensualidad, _ = catalogo
    with pytest.raises(ValueError, match="futura"):
        ejecutar_tool(db, "registrar_pago",
                      _pago(mensualidad, fecha_inicio=(fechas.hoy() + timedelta(days=2)).isoformat()),
                      mensaje_original="m")


def test_fecha_inicio_que_ya_vencio_se_rechaza(db, catalogo):
    mensualidad, _ = catalogo
    with pytest.raises(ValueError, match="vencida"):
        ejecutar_tool(db, "registrar_pago",
                      _pago(mensualidad, fecha_inicio=(fechas.hoy() - timedelta(days=60)).isoformat()),
                      mensaje_original="m")


def test_fecha_inicio_que_se_solapa_con_la_membresia_vigente_se_rechaza(db, catalogo):
    mensualidad, _ = catalogo
    ejecutar_tool(db, "registrar_pago", _pago(mensualidad), mensaje_original="primero")
    with pytest.raises(ValueError, match="solapa"):
        ejecutar_tool(db, "registrar_pago",
                      _pago(mensualidad, cliente_nombre="Natalia Osorio",
                            fecha_inicio=(fechas.hoy() - timedelta(days=3)).isoformat()),
                      mensaje_original="segundo")


def test_fecha_inicio_mal_escrita_da_un_error_claro(db, catalogo):
    mensualidad, _ = catalogo
    with pytest.raises(ValueError, match="fecha_inicio"):
        ejecutar_tool(db, "registrar_pago", _pago(mensualidad, fecha_inicio="14 de octubre"), mensaje_original="m")


def test_la_confirmacion_menciona_el_inicio():
    texto = describir_accion("registrar_pago", {
        "cliente_nombre": "Natalia Osorio", "monto_total": 50000, "metodo_pago": "EFECTIVO",
        "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "monto": 50000}], "fecha_inicio": "2026-10-14"})
    assert "14/10" in texto
