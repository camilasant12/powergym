"""«No, <corrección>»: cancela la propuesta pendiente y reinterpreta con la corrección."""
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
from app.services.confirmaciones import guardar_accion_pendiente, rechazar_con_correccion

TEL = "573001234567"
PAGO = {"cliente_nombre": "Camila Santos", "monto_total": 65000, "metodo_pago": "EFECTIVO",
        "lineas": [{"tipo": "PRODUCT_SALE", "monto": 15000}, {"tipo": "MEMBERSHIP_PAYMENT", "monto": 50000}]}


@pytest.fixture(autouse=True)
def sin_catalogo(monkeypatch):
    monkeypatch.setattr(confirmaciones, "describir_accion", lambda tool, args, db=None: f"[{tool}]")


def _pendiente(db):
    return guardar_accion_pendiente(db, TEL, "registrar_pago", dict(PAGO),
                                    "Se reportan 3 rutinas y una mensualidad para Camila Santos", "Camila")


@pytest.mark.parametrize("texto", [
    "No. Camila pagó una mensualidad solamente", "No, solo la mensualidad", "no: era otra persona",
    "NO - corrijo", "No!! Camila solo pagó mensualidad",
])
def test_un_no_con_correccion_cancela_y_devuelve_el_texto(db, texto):
    a = _pendiente(db)
    r = rechazar_con_correccion(db, TEL, texto)
    db.refresh(a)
    assert a.estado == EstadoAccionPendiente.RECHAZADA
    assert "Mensaje original: \"Se reportan 3 rutinas" in r and "Propuesta rechazada: [registrar_pago]" in r
    assert "Corrección recibida:" in r


@pytest.mark.parametrize("texto", ["No", "no", "no sé", "no entiendo", "nombre", "No.", "no, ", "Sí, pero..."])
def test_lo_que_no_es_una_correccion_no_se_toca(db, texto):
    a = _pendiente(db)
    assert rechazar_con_correccion(db, TEL, texto) is None
    db.refresh(a)
    assert a.estado == EstadoAccionPendiente.ESPERANDO_CONFIRMACION


def test_sin_propuesta_pendiente_no_hace_nada(db):
    assert rechazar_con_correccion(db, TEL, "No, solo la mensualidad") is None


def test_el_lote_se_describe_completo(db, monkeypatch):
    guardar_accion_pendiente(db, TEL, "lote", {"acciones": [{"tool": "registrar_pago", "argumentos": dict(PAGO)},
                                                             {"tool": "registrar_deuda", "argumentos": {"monto": 1}}],
                                               "dudas": []}, "mensaje", "Camila")
    r = rechazar_con_correccion(db, TEL, "No, solo el pago")
    assert "[registrar_pago]; [registrar_deuda]" in r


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


def _payload(texto, wamid):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}]}}]}]}


def test_por_el_webhook_la_correccion_llega_al_agente_con_contexto(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _pendiente(db)
    recibidos = []

    def agente(db, contenido, reportado_por):
        recibidos.append(contenido)
        return {"tipo": "ignorado", "contenido": "x", "uso": {}}

    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente", agente)
    TestClient(app).post("/webhook", json=_payload("No. Camila pagó una mensualidad solamente", "c1"))
    assert len(recibidos) == 1
    assert "3 rutinas" in recibidos[0] and "Camila pagó una mensualidad solamente" in recibidos[0]
    with sqlite_app() as db:
        assert db.query(AccionPendiente).one().estado == EstadoAccionPendiente.RECHAZADA


def test_despues_de_la_correccion_un_si_no_confirma_la_propuesta_vieja(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _pendiente(db)
    ejecutadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool", lambda *a, **k: ejecutadas.append(1) or {})
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: {"tipo": "ambigua", "contenido": "¿Cuál?", "uso": {},
                                                              "dudas": [{"pregunta": "¿Cuál?", "texto_afectado": None}]})
    TestClient(app).post("/webhook", json=_payload("No, era otra persona", "c2"))
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: {"tipo": "ignorado", "contenido": "x", "uso": {}})
    TestClient(app).post("/webhook", json=_payload("sí", "c3"))
    assert ejecutadas == []
