# tests/test_consulta_ambigua_y_pago.py
"""Consulta ambigua = se pregunta al momento (sin número de duda) y el comando 'pago P85'."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.models.models import Aclaracion, EstadoPago, MetodoPago, Pago
from app.services import agente
from app.services.detalle_pago import describir_pago, detectar_consulta_pago
from tests.test_agente_ignorar import _modelo_falso


def test_una_consulta_ambigua_se_pregunta_al_momento(db, monkeypatch):
    _modelo_falso(monkeypatch, ("pedir_aclaracion", {
        "pregunta": "¿Pagos de qué cliente o el cierre de hoy?", "es_consulta": True}))
    r = agente.procesar_mensaje_con_agente(db, "Lista de pagos", reportado_por="Guillén")
    final = agente.manejar_resultado_agente(db, r, telefono="573001111111", contenido="Lista de pagos",
                                            reportado_por="Guillén")
    assert final["status"] == "no_procesado" and "cierre de hoy" in final["mensaje_bot"]
    assert db.query(Aclaracion).count() == 0                       # no se guarda como duda numerada


def test_una_duda_de_una_operacion_sigue_aplazada(db, monkeypatch):
    _modelo_falso(monkeypatch, ("pedir_aclaracion", {"pregunta": "¿Cuánto pagó Mario?"}))
    r = agente.procesar_mensaje_con_agente(db, "Mario pagó", reportado_por="Guillén")
    final = agente.manejar_resultado_agente(db, r, telefono="573001111111", contenido="Mario pagó",
                                            reportado_por="Guillén")
    assert final["status"] == "ambigua_guardada" and "mensaje_bot" not in final


def test_si_hay_una_duda_de_operacion_y_otra_de_consulta_se_aplaza_todo(db, monkeypatch):
    _modelo_falso(monkeypatch,
                  ("pedir_aclaracion", {"pregunta": "¿Cuánto pagó Mario?", "es_consulta": False}),
                  ("pedir_aclaracion", {"pregunta": "¿Qué lista?", "es_consulta": True}))
    r = agente.procesar_mensaje_con_agente(db, "Mario pagó y lista", reportado_por="Guillén")
    assert not r.get("inmediata")


@pytest.mark.parametrize("texto,esperado", [
    ("pago P85", 85), ("Pago 85", 85), ("ver pago p85", 85), ("  mostrar pago P7 ", 7),
    ("pago de Juan", None), ("pagó 85", None), ("anular P85", None), ("pago", None),
])
def test_detectar_consulta_pago(texto, esperado):
    assert detectar_consulta_pago(texto) == esperado


def test_describir_un_pago_y_un_pago_inexistente(db):
    db.add(Pago(monto_total=Decimal("50000"), metodo_pago=MetodoPago.EFECTIVO, reportado_por="Guillén",
                mensaje_original="pagó"))
    db.commit()
    texto = describir_pago(db, 1)
    assert texto.startswith("P1 · Sin cliente") and "$50.000" in texto and "Efectivo" in texto
    assert "reportado por Guillén" in texto and "ANULADO" not in texto
    assert describir_pago(db, 999) == "No encuentro el pago P999."


def test_un_pago_anulado_lo_dice(db):
    db.add(Pago(monto_total=Decimal("20000"), metodo_pago=MetodoPago.EFECTIVO, reportado_por="Nana",
                mensaje_original="pagó", estado=EstadoPago.ANULADO))
    db.commit()
    assert "ANULADO" in describir_pago(db, 1)
