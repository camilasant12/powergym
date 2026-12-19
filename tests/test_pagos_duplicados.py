"""Una misma operación no se registra dos veces porque dos propuestas iguales esperaban el «sí»."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models.models import EstadoAccionPendiente
from app.services import confirmaciones
from app.services.confirmaciones import guardar_accion_pendiente, procesar_respuesta_confirmacion

NANA = "573003333333"
GUILLEN = "573001111111"

PAGO = {"cliente_nombre": "Kevin Cardona", "metodo_pago": "QR", "monto_total": 18000, "reportado_por": "Nana",
        "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": 3, "monto": 18000}]}


@pytest.fixture(autouse=True)
def tool_falsa(monkeypatch):
    llamadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool",
                        lambda db, tool, args, mensaje_original: llamadas.append((tool, args)) or {"pago_id": len(llamadas)})
    monkeypatch.setattr(confirmaciones, "describir_accion", lambda tool, args, db=None: f"pago de {args.get('cliente_nombre')}")
    return llamadas


def _propuesta(db, telefono=NANA, args=None, reportado_por="Nana"):
    return guardar_accion_pendiente(db, telefono=telefono, tool="registrar_pago", argumentos=dict(args or PAGO),
                                    mensaje_original="x", reportado_por=reportado_por)


def test_dos_propuestas_iguales_y_un_solo_si_registran_una_vez(db, tool_falsa):
    _propuesta(db)
    _propuesta(db)
    r = procesar_respuesta_confirmacion(db, NANA, "Si")
    assert len(tool_falsa) == 1
    assert r["tipo"] == "ejecutada" and r["registradas"] == 1
    assert "no lo repetí" in r["mensaje_bot"]


def test_dos_propuestas_distintas_se_registran_las_dos(db, tool_falsa):
    _propuesta(db)
    _propuesta(db, args={**PAGO, "cliente_nombre": "Karen García"})
    r = procesar_respuesta_confirmacion(db, NANA, "Si")
    assert len(tool_falsa) == 2 and r["registradas"] == 2


def test_el_mismo_pago_reportado_por_dos_personas_se_registra_una_vez(db, tool_falsa):
    """Nana y Guillén mandaron el mismo pago: cada uno confirma el suyo, pero es uno solo."""
    _propuesta(db, telefono=NANA, reportado_por="Nana")
    _propuesta(db, telefono=GUILLEN, args={**PAGO, "reportado_por": "Guillén"}, reportado_por="Guillén")
    a = procesar_respuesta_confirmacion(db, NANA, "Si")
    b = procesar_respuesta_confirmacion(db, GUILLEN, "Si")
    assert len(tool_falsa) == 1
    assert a["tipo"] == "ejecutada" and "no lo repetí" not in a.get("mensaje_bot", "")
    assert b["duplicada"] is True and "no lo repetí" in b["mensaje_bot"]


def test_el_mismo_pago_mucho_despues_si_se_registra(db, tool_falsa):
    """El pago semanal de la semana siguiente (o un rato después) no es un duplicado."""
    vieja = _propuesta(db)
    procesar_respuesta_confirmacion(db, NANA, "Si")
    vieja.timestamp = datetime.now(timezone.utc) - timedelta(minutes=30)
    db.commit()
    _propuesta(db)
    procesar_respuesta_confirmacion(db, NANA, "Si")
    assert len(tool_falsa) == 2


def test_la_propuesta_repetida_queda_descartada(db, tool_falsa):
    _propuesta(db)
    segunda = _propuesta(db)
    procesar_respuesta_confirmacion(db, NANA, "Si")
    db.refresh(segunda)
    assert segunda.estado == EstadoAccionPendiente.EXPIRADA


def test_un_lote_no_repite_lo_que_ya_se_confirmo(db, tool_falsa):
    _propuesta(db)
    procesar_respuesta_confirmacion(db, NANA, "Si")
    otro = {**PAGO, "cliente_nombre": "Karen García"}
    guardar_accion_pendiente(db, telefono=NANA, tool="lote",
                             argumentos={"acciones": [{"tool": "registrar_pago", "argumentos": dict(PAGO)},
                                                      {"tool": "registrar_pago", "argumentos": otro}], "dudas": []},
                             mensaje_original="x", reportado_por="Nana")
    r = procesar_respuesta_confirmacion(db, NANA, "Si")
    assert [a["cliente_nombre"] for _, a in tool_falsa] == ["Kevin Cardona", "Karen García"]
    assert "ya estaba registrada" in r["mensaje_bot"] and "1 operaciones registradas" in r["mensaje_bot"]
