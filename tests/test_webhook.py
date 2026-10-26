import pytest
import json

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import Aclaracion, EstadoAclaracion, MensajeRaw
from app.routers import webhook
from app.services.aclaraciones import guardar_aclaracion

@pytest.fixture(autouse=True)
def sin_filtro_de_numeros(monkeypatch):
    """Los tests no deben depender del .env: se desactiva el filtro de números autorizados."""
    monkeypatch.delenv("WHATSAPP_ALLOWED_NUMBERS", raising=False)
    monkeypatch.delenv("WHATSAPP_EQUIPO", raising=False)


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
    # "respuesta" es el texto que el gateway escribe en el grupo
    assert response.json() == {"status": "consulta_resuelta", "resultado": "ok", "respuesta": "ok"}


def test_webhook_ignora_mensaje_duplicado(monkeypatch):
    """El mismo mensaje de WhatsApp (mismo id) entregado dos veces se procesa una sola vez."""
    llamadas = []

    def agente_falso(db, contenido, reportado_por):
        llamadas.append(contenido)
        return {"tipo": "consulta_resuelta", "contenido": "ok"}

    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente", agente_falso)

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
                        "id": "wamid.ABC123",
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
        cliente = TestClient(app)
        primera = cliente.post("/webhook", json=payload)
        segunda = cliente.post("/webhook", json=payload)
        with session_factory() as db:
            guardados = db.query(MensajeRaw).count()
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)

    assert primera.json()["status"] == "consulta_resuelta"
    assert segunda.json() == {"status": "duplicado"}   # sin "respuesta": el bot no dice nada
    assert guardados == 1
    assert len(llamadas) == 1                          # el agente (y su costo) corrió una sola vez


def test_charla_no_resuelve_una_aclaracion_pendiente(monkeypatch):
    """Si alguien con una aclaración pendiente escribe charla, el bot calla y la aclaración sigue abierta."""
    monkeypatch.setattr(
        webhook, "procesar_respuesta_aclaracion",
        lambda db, aclaracion, texto, reportado_por: {"tipo": "ignorado", "contenido": "charla", "uso": {}},
    )
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        with session_factory() as db:
            yield db

    with session_factory() as db:
        guardar_aclaracion(db, telefono="573001234567", mensaje_original="Camilo pagó",
                           pregunta_generada="¿Cuánto pagó Camilo?", reportado_por="Guillén")

    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "id": "wamid.CHARLA1", "from": "573001234567", "type": "text",
        "timestamp": "1788048000", "text": {"body": "jajaja ya voy para allá"},
    }]}}]}]}

    app.dependency_overrides[get_db] = override_get_db
    try:
        respuesta = TestClient(app).post("/webhook", json=payload).json()
        with session_factory() as db:
            estado = db.query(Aclaracion).one().estado
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)

    assert respuesta["status"] == "ignorado"
    assert respuesta["respuesta"] is None      # el gateway no escribe nada
    assert estado == EstadoAclaracion.PENDIENTE
