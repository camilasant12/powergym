"""Responder citando un mensaje de WhatsApp: la respuesta va a las dudas de ese mensaje."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import Aclaracion, EstadoAclaracion
from app.routers import webhook
from app.services import agente as agente_mod
from app.services.aclaraciones import dudas_de_la_cita, guardar_aclaracion

TEL = "573001234567"
REPORTE = "13 de octubre\n- Jessica Prieto pinto (Mensualidad)\n- María Martinez González (Quincena)"


def _dos_dudas(db, telefono=TEL):
    a = guardar_aclaracion(db, telefono, REPORTE, "¿María Martinez González es una de estas?", "Betty")
    b = guardar_aclaracion(db, telefono, REPORTE, "Jessica Prieto no aparece. ¿Es nueva?", "Betty")
    return a, b


def test_citar_el_aviso_del_bot_encuentra_las_dudas_por_su_numero(db):
    a, b = _dos_dudas(db)
    otra = guardar_aclaracion(db, TEL, "otro mensaje", "¿otra?", "Betty")
    aviso = f"❓ Necesito aclarar:\nD{a.id}: ¿...?\nD{b.id}: ¿...?\nResponde con su número"
    assert [x.id for x in dudas_de_la_cita(db, aviso)] == [a.id, b.id]
    assert otra.id not in [x.id for x in dudas_de_la_cita(db, aviso)]


def test_citar_el_reporte_original_encuentra_sus_dudas_aunque_cambie_el_espaciado(db):
    a, b = _dos_dudas(db)
    assert [x.id for x in dudas_de_la_cita(db, REPORTE.replace("\n", "  \n"))] == [a.id, b.id]


def test_citar_algo_sin_dudas_o_resueltas_no_devuelve_nada(db):
    a, b = _dos_dudas(db)
    a.estado = EstadoAclaracion.RESUELTA
    db.commit()
    assert [x.id for x in dudas_de_la_cita(db, REPORTE)] == [b.id]
    assert dudas_de_la_cita(db, "charla cualquiera") == []
    assert dudas_de_la_cita(db, None) == []


@pytest.fixture
def sqlite_app(monkeypatch):
    monkeypatch.delenv("WHATSAPP_ALLOWED_NUMBERS", raising=False)
    monkeypatch.delenv("WHATSAPP_EQUIPO", raising=False)
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "false")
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


def _payload(texto, wamid, cita=None):
    m = {"id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}
    if cita:
        m["context"] = {"id": "q1", "text": cita}
    return {"entry": [{"changes": [{"value": {"messages": [m]}}]}]}


def test_por_el_webhook_la_respuesta_citada_llega_con_las_dos_preguntas(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        a, b = _dos_dudas(db)
        ids = (a.id, b.id)
    vistos = []

    def agente(db, texto, reportado_por):
        vistos.append(texto)
        return {"tipo": "ambigua", "contenido": "¿Y el monto?", "uso": {}, "dudas": []}

    monkeypatch.setattr(agente_mod, "procesar_mensaje_con_agente", agente)
    r = TestClient(app).post("/webhook", json=_payload("Son clientes nuevas", "w1", cita=REPORTE))
    assert r.status_code == 200
    assert len(vistos) == 1
    assert f"D{ids[0]}:" in vistos[0] and f"D{ids[1]}:" in vistos[0] and "Son clientes nuevas" in vistos[0]


def test_sin_cita_con_dos_dudas_abiertas_no_se_adivina(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _dos_dudas(db)
    llamadas = []
    monkeypatch.setattr(webhook, "resolver_duda", lambda *a, **k: llamadas.append(1))
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, t, reportado_por: {"tipo": "ignorado", "contenido": "x", "uso": {}})
    TestClient(app).post("/webhook", json=_payload("Son clientes nuevas", "w2"))
    assert llamadas == []


def test_al_registrar_se_cierran_todas_las_dudas_de_la_cita(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        a, b = _dos_dudas(db)
        ids = (a.id, b.id)
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "false")
    monkeypatch.setattr(agente_mod, "procesar_mensaje_con_agente",
                        lambda db, t, reportado_por: {"tipo": "ignorado_ok", "contenido": "x", "uso": {}})
    monkeypatch.setattr(agente_mod, "manejar_resultado_agente",
                        lambda *a, **k: {"status": "accion_ejecutada"})
    TestClient(app).post("/webhook", json=_payload("Son clientes nuevas", "w3", cita=REPORTE))
    with sqlite_app() as db:
        assert {x.estado for x in db.query(Aclaracion).filter(Aclaracion.id.in_(ids))} == {EstadoAclaracion.RESUELTA}
