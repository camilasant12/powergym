# tests/test_anulaciones.py
"""Anular un pago: deja de contar en todo, deshace lo que generó y queda auditado."""
from decimal import Decimal

import pytest

from app.models.models import (
    Cliente, Deuda, Evento, EstadoDeuda, EstadoMembresia, EstadoPago, MetodoPago,
    Membresia, TipoMembresia, TipoMembresiaEnum, TipoPago,
)
from app.services import fechas
from app.services.anulaciones import anular_pago, detectar_anulacion, manejar_anulacion
from app.services.deudas import get_customer_balance
from app.services.membresias import activar_membresia, get_membresia_estado, obtener_membresias_por_vencer
from app.services.pagos import get_pagos_cliente, registrar_pago, registrar_pago_parcial
from app.services.reportes import get_cierre_diario

GUILLEN, BETTY, NANA = "573001111111", "573002222222", "573003333333"


@pytest.fixture
def mensualidad(db):
    t = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _pagar_mensualidad(db, cliente, mensualidad, quien="Guillén"):
    return registrar_pago(
        db=db, cliente_id=cliente.id, monto_total=Decimal("50000"), metodo_pago=MetodoPago.EFECTIVO,
        lineas=[{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": mensualidad.id}],
        reportado_por=quien, mensaje_original="pagó mensualidad",
    )


def test_anular_pago_lo_saca_de_cierre_consultas_y_membresia(db, cliente, mensualidad):
    pago = _pagar_mensualidad(db, cliente, mensualidad)
    assert get_cierre_diario(db)["total_general"] == Decimal("50000")
    assert get_membresia_estado(db, cliente.id)["estado"] == "ACTIVA"

    r = anular_pago(db, pago.id, anulado_por="Betty", motivo="se registró dos veces")

    assert r["pago"].estado == EstadoPago.ANULADO
    assert r["membresias_canceladas"] == 1
    assert db.query(Membresia).one().estado == EstadoMembresia.CANCELADA
    assert get_cierre_diario(db)["total_general"] == Decimal("0")      # ya no cuenta en caja
    assert get_pagos_cliente(db, cliente.id) == []                      # el agente no lo ve como pago
    assert get_membresia_estado(db, cliente.id)["estado"] == "SIN_MEMBRESIA"
    assert obtener_membresias_por_vencer(db, days=60) == []             # ni vence


def test_anular_deja_un_evento_con_lo_que_se_deshizo(db, cliente, mensualidad):
    pago = _pagar_mensualidad(db, cliente, mensualidad)
    anular_pago(db, pago.id, anulado_por="Betty", motivo="duplicado")
    e = db.query(Evento).filter_by(tipo="PAGO_ANULADO").one()
    assert e.ref_pago_id == pago.id and e.reportado_por == "Betty"
    assert e.datos["monto"] == "50000.00" and e.datos["cliente"] == cliente.nombre
    assert e.datos["reportado_por_original"] == "Guillén"
    assert len(e.datos["membresias_canceladas"]) == 1


def test_anular_un_pago_parcial_anula_tambien_su_saldo(db, cliente, mensualidad):
    r = registrar_pago_parcial(
        db, cliente_id=cliente.id, monto_pagado=Decimal("20000"), monto_esperado=Decimal("50000"),
        metodo_pago=MetodoPago.EFECTIVO, reportado_por="Guillén", mensaje_original="abonó 20",
        tipo_membresia_id=mensualidad.id,
    )
    assert r["deuda"].pago_id == r["pago"].id
    assert get_customer_balance(db, cliente.id) == Decimal("30000")

    anular_pago(db, r["pago"].id, anulado_por="Betty")

    assert db.get(Deuda, r["deuda"].id).estado == EstadoDeuda.ANULADA
    assert get_customer_balance(db, cliente.id) == Decimal("0")


def test_no_se_puede_anular_dos_veces(db, cliente, mensualidad):
    pago = _pagar_mensualidad(db, cliente, mensualidad)
    anular_pago(db, pago.id, anulado_por="Betty")
    with pytest.raises(ValueError, match="ya estaba anulado"):
        anular_pago(db, pago.id, anulado_por="Betty")


def test_la_renovacion_no_se_encadena_a_una_membresia_cancelada(db, cliente, mensualidad):
    pago = _pagar_mensualidad(db, cliente, mensualidad)          # empezaba hoy y vencía en 30 días
    anular_pago(db, pago.id, anulado_por="Betty")
    nueva = activar_membresia(db, cliente.id, mensualidad.id, reportado_por="Guillén", mensaje_original="x")
    assert nueva.fecha_inicio == fechas.hoy()                      # no el día 31


def test_avisa_si_habia_una_membresia_posterior(db, cliente, mensualidad):
    primero = _pagar_mensualidad(db, cliente, mensualidad)
    _pagar_mensualidad(db, cliente, mensualidad)                   # renovación encadenada
    r = anular_pago(db, primero.id, anulado_por="Betty")
    assert r["membresias_posteriores"] is True


@pytest.mark.parametrize("texto,esperado", [
    ("anular 45", 45), ("Anular P45", 45), ("  anular p 7  ", 7),
    ("anular el pago de Juan", None), ("anular", None), ("no anules nada 45", None), ("anular 45 por favor", None),
])
def test_detectar_anulacion(texto, esperado):
    assert detectar_anulacion(texto) == esperado


def test_quien_puede_anular(db, cliente, mensualidad, monkeypatch):
    monkeypatch.setenv("WHATSAPP_ADMINS", BETTY)
    monkeypatch.setenv("WHATSAPP_EQUIPO", f"{GUILLEN}:Guillén,{BETTY}:Betty,{NANA}:Nana")
    pago = _pagar_mensualidad(db, cliente, mensualidad, quien="Guillén")

    # Nana no lo reportó y no es admin
    r = manejar_anulacion(db, pago.id, NANA)
    assert r["status"] == "anulacion_rechazada" and "Guillén" in r["mensaje_bot"]
    assert db.get(type(pago), pago.id).estado == EstadoPago.CONFIRMADO

    # Guillén sí: es quien lo reportó
    r = manejar_anulacion(db, pago.id, GUILLEN)
    assert r["status"] == "pago_anulado"
    assert f"P{pago.id}" in r["mensaje_bot"] and "$50.000" in r["mensaje_bot"]


def test_un_admin_puede_anular_lo_de_otro(db, cliente, mensualidad, monkeypatch):
    monkeypatch.setenv("WHATSAPP_ADMINS", BETTY)
    monkeypatch.setenv("WHATSAPP_EQUIPO", f"{GUILLEN}:Guillén,{BETTY}:Betty")
    pago = _pagar_mensualidad(db, cliente, mensualidad, quien="Guillén")
    assert manejar_anulacion(db, pago.id, BETTY)["status"] == "pago_anulado"


def test_anular_un_pago_que_no_existe(db):
    assert "No encuentro el pago P999" in manejar_anulacion(db, 999, BETTY)["mensaje_bot"]
