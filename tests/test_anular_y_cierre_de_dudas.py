"""«Anular pago <nombre>» sin número, cerrar una duda a mano y que una pregunta no se tome como respuesta."""
from types import SimpleNamespace

import pytest

from app.services import anulaciones
from app.services.aclaraciones import es_cierre_manual, guardar_aclaracion, parece_respuesta
from app.services.agente import resolver_duda
from app.models.models import Aclaracion, EstadoAclaracion


@pytest.mark.parametrize("texto,nombre", [
    ("Anular Pago Laura Juliana Trujillo", "Laura Juliana Trujillo"),
    ("anula el pago de Laura", "Laura"),
    ("cancelar abono de Juan Pérez", "Juan Pérez"),
    ("borrar la mensualidad de Ana", "Ana"),
])
def test_anular_por_nombre(texto, nombre):
    assert anulaciones.detectar_anulacion_por_nombre(texto) == nombre


@pytest.mark.parametrize("texto", [
    "Anular P293", "anular 45", "anular pago P293", "cancelar la deuda de Juan", "anular", "Laura anuló el pago",
])
def test_no_es_anular_por_nombre(texto):
    assert anulaciones.detectar_anulacion_por_nombre(texto) is None


def test_ayuda_anular_lista_los_pagos_con_su_numero(monkeypatch):
    monkeypatch.setattr(anulaciones.gym, "buscar_cliente", lambda db, nombre_buscado: [SimpleNamespace(id=5, nombre="Laura Juliana Trujillo")])
    monkeypatch.setattr(anulaciones.gym, "get_pagos_cliente", lambda db, cid: [
        {"pago_id": 294, "fecha": "2026-11-06", "monto_total": "35000", "estado": "CONFIRMADO", "lineas": [{"tipo": "GYM", "concepto": "Mensualidad"}]},
        {"pago_id": 293, "fecha": "2026-11-06", "monto_total": "35000", "estado": "CONFIRMADO", "lineas": [{"tipo": "GYM", "concepto": "Mensualidad"}]},
    ])
    t = anulaciones.ayuda_anular(None, "Laura")["mensaje_bot"]
    assert "P294" in t and "P293" in t and "$35.000" in t and "Anular P294" in t


def test_ayuda_anular_sin_cliente_o_sin_pagos(monkeypatch):
    monkeypatch.setattr(anulaciones.gym, "buscar_cliente", lambda db, nombre_buscado: [])
    assert "No encuentro a Zoe" in anulaciones.ayuda_anular(None, "Zoe")["mensaje_bot"]
    monkeypatch.setattr(anulaciones.gym, "buscar_cliente", lambda db, nombre_buscado: [SimpleNamespace(id=5, nombre="Zoe Q")])
    monkeypatch.setattr(anulaciones.gym, "get_pagos_cliente", lambda db, cid: [])
    assert "no tiene pagos" in anulaciones.ayuda_anular(None, "Zoe")["mensaje_bot"]


@pytest.mark.parametrize("texto", ["resuelta", "duda resuelta", "cerrar", "Ignorar", "cancelar la duda", "descartar."])
def test_cierre_manual(texto):
    assert es_cierre_manual(texto)


@pytest.mark.parametrize("texto", ["50 mil mensualidad", "es un abono", "resuelta por Juan", ""])
def test_no_es_cierre_manual(texto):
    assert not es_cierre_manual(texto)


@pytest.mark.parametrize("texto", [
    "Cuando se le vence a Laura Juliana Trujillo", "¿quién debe?", "Cuánto debe Galindo", "qué pagó hoy", "vence hoy?",
])
def test_una_pregunta_no_es_respuesta(texto):
    assert not parece_respuesta(texto)


def test_cerrar_una_duda_a_mano_no_registra_nada(db):
    a = guardar_aclaracion(db, "5730000", "Anular pago Laura", "¿Cuál es el problema?", "Camila")
    r = resolver_duda(db, a.id, "duda resuelta", telefono="5730000", reportado_por="Camila")
    assert r["status"] == "duda_cerrada" and f"D{a.id} cerrada" in r["mensaje_bot"]
    assert db.get(Aclaracion, a.id).estado == EstadoAclaracion.RESUELTA
