import json

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import MensajeRaw
from app.routers import webhook


def test_webhook_guarda_mensaje_raw(monkeypatch):
    # evita llamar a la API real de Claude durante el test
    monkeypatch.setattr(
        webhook, "procesar_mensaje_con_agente",
        lambda db, contenido, reportado_por: {"tipo": "consulta_resuelta", "contenido": "ok"},
    )

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        with session_factory() as db:
            yield db

    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "messages": [{
                        "from": "573001234567",
                        "type": "text",
                        "timestamp": "1788048000",
                        "text": {"body": "Juan pagó la mensualidad"},
                    }]
                }
            }]
        }]
    }

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).post("/webhook", json=payload)
        with session_factory() as db:
            guardado = db.query(MensajeRaw).one()
            assert guardado.telefono == "573001234567"
            assert guardado.tipo == "text"
            assert guardado.mensaje == "Juan pagó la mensualidad"
            assert json.loads(guardado.payload_raw) == payload
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)

    assert response.status_code == 200
    assert response.json() == {"status": "consulta_resuelta", "resultado": "ok"}
