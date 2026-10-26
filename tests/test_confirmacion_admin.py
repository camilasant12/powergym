# tests/test_confirmacion_admin.py
"""Betty (admin) confirmando o cancelando lo que reportó otra persona, con sus salvaguardas."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models.models import AccionPendiente, EstadoAccionPendiente
from app.services import confirmaciones
from app.services.confirmaciones import guardar_accion_pendiente, procesar_confirmacion_admin

GUILLEN = "573001111111"
NANA = "573003333333"
BETTY = "573002222222"


@pytest.fixture(autouse=True)
def tool_falsa(monkeypatch):
    llamadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool",
                        lambda db, tool, args, mensaje_original: llamadas.append(tool) or {"ok": True})
    return llamadas


def _pendiente(db, telefono, nombre):
    return guardar_accion_pendiente(db, telefono=telefono, tool="registrar_pago",
                                    argumentos={"monto": 50000}, mensaje_original="x",
                                    reportado_por=nombre)


def _estado(db, accion):
    db.refresh(accion)
    return accion.estado


def test_admin_confirma_la_accion_de_otro(db, tool_falsa):
    accion = _pendiente(db, GUILLEN, "Guillén")
    r = procesar_confirmacion_admin(db, BETTY, "sí")
    assert r["tipo"] == "ejecutada"
    assert tool_falsa == ["registrar_pago"]
    assert _estado(db, accion) == EstadoAccionPendiente.CONFIRMADA


def test_admin_cancela_la_accion_de_otro(db, tool_falsa):
    accion = _pendiente(db, GUILLEN, "Guillén")
    r = procesar_confirmacion_admin(db, BETTY, "cancela")
    assert r["tipo"] == "rechazada"
    assert tool_falsa == []
    assert _estado(db, accion) == EstadoAccionPendiente.RECHAZADA


@pytest.mark.parametrize("palabra", ["ok", "dale", "listo", "correcto", "jaja"])
def test_palabras_de_charla_no_confirman_por_otro(db, tool_falsa, palabra):
    accion = _pendiente(db, GUILLEN, "Guillén")
    assert procesar_confirmacion_admin(db, BETTY, palabra)["tipo"] == "no_es_respuesta"
    assert tool_falsa == []
    assert _estado(db, accion) == EstadoAccionPendiente.ESPERANDO_CONFIRMACION


def test_una_pendiente_vieja_no_se_puede_confirmar(db, tool_falsa):
    accion = _pendiente(db, GUILLEN, "Guillén")
    tarde = datetime.now(timezone.utc) + timedelta(minutes=90)
    assert procesar_confirmacion_admin(db, BETTY, "sí", ahora=tarde)["tipo"] == "no_es_respuesta"
    assert tool_falsa == []
    assert _estado(db, accion) == EstadoAccionPendiente.ESPERANDO_CONFIRMACION


def test_con_varias_pendientes_no_adivina(db, tool_falsa):
    a1 = _pendiente(db, GUILLEN, "Guillén")
    a2 = _pendiente(db, NANA, "Nana")
    r = procesar_confirmacion_admin(db, BETTY, "sí")
    assert r["tipo"] == "varias_pendientes"
    assert "Guillén" in r["mensaje_bot"] and "Nana" in r["mensaje_bot"]
    assert tool_falsa == []
    assert _estado(db, a1) == _estado(db, a2) == EstadoAccionPendiente.ESPERANDO_CONFIRMACION


def test_no_cuenta_lo_pendiente_del_propio_admin(db, tool_falsa):
    _pendiente(db, BETTY, "Betty")
    assert procesar_confirmacion_admin(db, BETTY, "sí")["tipo"] == "no_es_respuesta"
    assert tool_falsa == []
