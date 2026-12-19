"""El aviso de transferencia es solo un aviso (no pregunta nada) y un «Sí» suelto no genera una duda."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.routers import webhook
from app.services.aclaraciones import es_acuse
from app.services.transferencias import aviso_si_corresponde

TEL = "573001234567"


@pytest.mark.parametrize("texto", ["Si", "Sí", "sii", "ok", "OK listo", "dale", "Listo!", "👍", "si ok gracias", "Vale."])
def test_acuses(texto):
    assert es_acuse(texto)


@pytest.mark.parametrize("texto", [
    "Si Ana pagó mensualidad", "ok 50 mil", "sí, cliente nuevo", "listo Pedro", "Pedro", "Ana mensualidad",
    "", "¿Sí?", "ok ok ok ok", "5000", "sí 👍 Ana",
])
def test_lo_que_no_es_un_acuse(texto):
    assert not es_acuse(texto)


def test_el_aviso_ya_no_pregunta_a_que_corresponde():
    from tests.test_transferencias import CORREO, AHORA
    aviso, _ = aviso_si_corresponde(CORREO, ahora=AHORA)
    assert aviso.startswith("💸 Llegó una transferencia de ") and "¿" not in aviso and "corresponde" not in aviso


@pytest.fixture
def http(monkeypatch):
    monkeypatch.delenv("WHATSAPP_ALLOWED_NUMBERS", raising=False)
    monkeypatch.delenv("WHATSAPP_EQUIPO", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)

    def _db():
        s = fabrica()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.clear()


def _payload(texto, wamid):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}]}}]}]}


def test_un_si_suelto_no_llega_al_modelo_ni_genera_duda(http, monkeypatch):
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda *a, **k: pytest.fail("un «Sí» suelto no debe llegar al modelo"))
    r = http.post("/webhook", json=_payload("Si", "a1")).json()
    assert r["status"] == "ignorado" and r["respuesta"] is None
