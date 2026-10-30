"""Una propuesta que espera sí/no vence: un «ok» horas después no registra nada."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import AccionPendiente, EstadoAccionPendiente
from app.routers import webhook
from app.services import confirmaciones
from app.services.confirmaciones import expirar_vencidas, guardar_accion_pendiente, hay_accion_pendiente

TEL = "573001234567"


def _accion(db, hace_min):
    a = guardar_accion_pendiente(db, TEL, "registrar_pago", {"monto_total": 50000}, "Juan pagó", "Guillén")
    a.timestamp = datetime.now(timezone.utc) - timedelta(minutes=hace_min)
    db.commit()
    return a


def test_una_propuesta_reciente_sigue_vigente(db):
    a = _accion(db, 5)
    assert hay_accion_pendiente(db, TEL).id == a.id


def test_una_propuesta_vieja_se_descarta(db):
    a = _accion(db, 45)
    assert hay_accion_pendiente(db, TEL) is None
    db.refresh(a)
    assert a.estado == EstadoAccionPendiente.EXPIRADA


def test_la_vigencia_se_configura(db, monkeypatch):
    monkeypatch.setenv("ACCION_PENDIENTE_MINUTOS", "120")
    _accion(db, 45)
    assert hay_accion_pendiente(db, TEL) is not None


def test_expirar_devuelve_lo_que_vencio(db):
    a = _accion(db, 45)
    assert [x.id for x in expirar_vencidas(db, TEL)] == [a.id]
    assert expirar_vencidas(db, TEL) == []


def _payload(texto, wamid):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}]}}]}]}


@pytest.fixture
def sqlite_app(monkeypatch):
    monkeypatch.delenv("WHATSAPP_ALLOWED_NUMBERS", raising=False)
    monkeypatch.delenv("WHATSAPP_EQUIPO", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)

    def override():
        with fabrica() as db:
            yield db

    app.dependency_overrides[get_db] = override
    yield fabrica
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)


def test_un_si_tardio_no_registra_y_avisa(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _accion(db, 90)
    ejecutadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda *a, **k: ejecutadas.append(1) or {})
    r = TestClient(app).post("/webhook", json=_payload("ok", "v1")).json()
    assert ejecutadas == [] and r["status"] == "accion_vencida" and "venció" in r["respuesta"]


def test_un_si_a_tiempo_si_registra(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _accion(db, 3)
    ejecutadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda *a, **k: ejecutadas.append(1) or {"ok": True})
    r = TestClient(app).post("/webhook", json=_payload("sí", "v2")).json()
    assert ejecutadas == [1] and r["status"] == "accion_ejecutada"


def test_charla_tras_vencer_no_avisa_nada(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _accion(db, 90)
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: {"tipo": "ignorado", "contenido": "charla", "uso": {}})
    r = TestClient(app).post("/webhook", json=_payload("jajaja ya voy", "v3")).json()
    assert r.get("respuesta") is None
