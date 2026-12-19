"""Si el modelo manda como cliente_id algo que no es un número («UNKNOWN»), Python lo descarta antes de proponer nada."""
import json
from types import SimpleNamespace

import pytest

from app.services import agente
from app.services.agente_tools import limpiar_cliente_id, validar_cliente_presente


@pytest.mark.parametrize("valor, esperado", [
    (5, 5), (None, None), ("UNKNOWN", None), ("", None), ("null", None), ("  12 ", 12), ("12", 12), (7.0, 7),
    (7.5, None), (True, None), ([], None),
])
def test_limpiar_cliente_id(valor, esperado):
    assert limpiar_cliente_id({"cliente_id": valor, "monto": 1})["cliente_id"] == esperado


def test_sin_cliente_id_no_se_toca():
    e = {"cliente_nombre": "Ana"}
    assert limpiar_cliente_id(e) == e


def _pago(**extra):
    return {"metodo_pago": "EFECTIVO", "monto_total": 50000,
            "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": 1, "monto": 50000}], **extra}


def test_un_pago_de_membresia_sin_cliente_pregunta_de_quien_es():
    assert "¿De quién es este pago?" in validar_cliente_presente("registrar_pago", _pago())
    assert validar_cliente_presente("registrar_pago", _pago(cliente_nombre="Ana Pérez")) is None
    assert validar_cliente_presente("registrar_pago", _pago(cliente_id=3)) is None
    # una rutina o un producto sin cliente es válido (venta sin cliente identificado)
    venta = {"lineas": [{"tipo": "PRODUCT_SALE", "producto_servicio_id": 1, "monto": 5000}]}
    assert validar_cliente_presente("registrar_pago", venta) is None
    assert validar_cliente_presente("pagar_deuda", {"monto": 1000})


def _respuesta(*tool_calls):
    bloques = [SimpleNamespace(type="tool_use", id=f"t{i}", name=n, input=a) for i, (n, a) in enumerate(tool_calls)]
    uso = SimpleNamespace(input_tokens=1, output_tokens=1, cache_creation_input_tokens=0, cache_read_input_tokens=0)
    return SimpleNamespace(content=bloques, stop_reason="tool_use", usage=uso)


def _modelo_falso(monkeypatch, *tool_calls):
    monkeypatch.setattr(agente, "obtener_catalogo_para_prompt", lambda db: {
        "productos_servicios": "", "tipos_membresia": "", "montos_unicos": ""})
    monkeypatch.setattr(agente, "client", SimpleNamespace(
        messages=SimpleNamespace(create=lambda **kw: _respuesta(*tool_calls))))


def test_cliente_id_unknown_sin_nombre_termina_en_una_pregunta_y_no_en_una_propuesta(db, monkeypatch):
    _modelo_falso(monkeypatch, ("registrar_pago", _pago(cliente_id="UNKNOWN")))
    r = agente.procesar_mensaje_con_agente(db, "pagó mensualidad", reportado_por="Nana")
    assert r["tipo"] == "ambigua"
    assert "UNKNOWN" not in json.dumps(r, default=str)
    assert "¿De quién es este pago?" in json.dumps(r["contenido"], ensure_ascii=False, default=str)
