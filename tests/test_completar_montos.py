"""Cantidad × precio y totales los calcula el backend; el modelo solo manda lo que dice el mensaje."""
from decimal import Decimal

import pytest

from app.models.models import ProductoServicio, TipoMembresia, TipoMembresiaEnum, TipoProductoServicio
from app.services.agente_tools import completar_montos, validar_montos_contra_catalogo


@pytest.fixture
def cat(db):
    m = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    rutina = ProductoServicio(nombre="rutina", precio_referencia=Decimal("5000"), tipo=TipoProductoServicio.SERVICIO)
    agua = ProductoServicio(nombre="agua", precio_referencia=Decimal("500"), tipo=TipoProductoServicio.PRODUCTO)
    db.add_all([m, rutina, agua])
    db.commit()
    return m, rutina, agua


def test_tres_rutinas_se_calculan_en_el_backend(db, cat):
    _, rutina, _ = cat
    r = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "lineas": [
        {"tipo": "PRODUCT_SALE", "cantidad": 3, "producto_servicio_id": rutina.id}]})
    assert r["lineas"][0]["monto"] == 15000 and r["monto_total"] == 15000 and "cantidad" not in r["lineas"][0]
    assert validar_montos_contra_catalogo(db, "registrar_pago", r) is None


def test_sin_cantidad_ni_monto_es_una_unidad(db, cat):
    m, _, _ = cat
    r = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "lineas": [
        {"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": m.id}]})
    assert r["lineas"][0]["monto"] == 50000 and r["monto_total"] == 50000


def test_varias_lineas_suman_el_total(db, cat):
    _, _, agua = cat
    m, rutina, _ = cat
    r = completar_montos(db, "registrar_pago", {"metodo_pago": "NEQUI", "lineas": [
        {"tipo": "PRODUCT_SALE", "cantidad": 2, "producto_servicio_id": agua.id},
        {"tipo": "PRODUCT_SALE", "producto_servicio_id": rutina.id}]})
    assert [l["monto"] for l in r["lineas"]] == [1000, 5000] and r["monto_total"] == 6000


def test_el_total_que_calculo_mal_el_modelo_se_corrige(db, cat):
    _, rutina, _ = cat
    r = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "monto_total": 99999, "lineas": [
        {"tipo": "PRODUCT_SALE", "cantidad": 3, "producto_servicio_id": rutina.id}]})
    assert r["monto_total"] == 15000


def test_una_cifra_explicita_del_mensaje_no_se_toca_y_se_valida(db, cat):
    m, _, _ = cat
    r = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "lineas": [
        {"tipo": "MEMBERSHIP_PAYMENT", "monto": 45000, "tipo_membresia_id": m.id}]})
    assert r["lineas"][0]["monto"] == 45000 and r["monto_total"] == 45000
    assert "no coincide" in validar_montos_contra_catalogo(db, "registrar_pago", r)


def test_el_abono_toma_el_esperado_del_catalogo(db, cat):
    m, _, _ = cat
    r = completar_montos(db, "registrar_pago_parcial", {"monto_pagado": 20000, "metodo_pago": "EFECTIVO",
                                                        "tipo_membresia_id": m.id})
    assert r["monto_esperado"] == 50000
    assert validar_montos_contra_catalogo(db, "registrar_pago_parcial", r) is None


def test_concepto_fuera_del_catalogo_queda_para_la_validacion(db, cat):
    r = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "lineas": [
        {"tipo": "PRODUCT_SALE", "cantidad": 2, "producto_servicio_id": 9999}]})
    assert r["lineas"][0].get("monto") is None
    assert "falta el monto" in validar_montos_contra_catalogo(db, "registrar_pago", r)


def test_no_modifica_lo_que_mando_el_modelo(db, cat):
    _, rutina, _ = cat
    original = {"metodo_pago": "EFECTIVO", "lineas": [{"tipo": "PRODUCT_SALE", "cantidad": 3, "producto_servicio_id": rutina.id}]}
    completar_montos(db, "registrar_pago", original)
    assert original["lineas"][0]["cantidad"] == 3 and "monto" not in original["lineas"][0]
