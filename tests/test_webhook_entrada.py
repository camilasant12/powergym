"""Entrada del webhook: JSON inválido y números no autorizados."""
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import MensajeRaw


def _con_sqlite():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)

    def override():
        with fabrica() as db:
            yield db

    app.dependency_overrides[get_db] = override
    return engine, fabrica


def _payload(numero, texto="Juan pagó"):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": "w1", "from": numero, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}]}}]}]}


def test_json_invalido_responde_400():
    engine, _ = _con_sqlite()
    try:
        r = TestClient(app).post("/webhook", content="esto no es json", headers={"content-type": "application/json"})
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert r.status_code == 400


def test_un_numero_fuera_de_la_lista_se_ignora_y_no_se_guarda(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ALLOWED_NUMBERS", "573001111111,573002222222")
    engine, fabrica = _con_sqlite()
    try:
        r = TestClient(app).post("/webhook", json=_payload("573009999999"))
        with fabrica() as db:
            guardados = db.query(MensajeRaw).count()
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert r.json() == {"status": "ignored"} and guardados == 0


def test_un_numero_de_la_lista_si_se_procesa(monkeypatch):
    monkeypatch.setenv("WHATSAPP_ALLOWED_NUMBERS", "573001111111")
    from app.routers import webhook
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: {"tipo": "ignorado", "contenido": "x", "uso": {}})
    engine, fabrica = _con_sqlite()
    try:
        r = TestClient(app).post("/webhook", json=_payload("573001111111"))
        with fabrica() as db:
            guardados = db.query(MensajeRaw).count()
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert r.status_code == 200 and r.json().get("status") != "ignored" and guardados == 1
