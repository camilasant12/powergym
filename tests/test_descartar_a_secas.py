"""«Descartar» a secas (sin D<n>) cierra la última duda abierta de quien lo escribe, y también cuando se escribe
citando la pregunta o dentro de la ventana de 10 minutos."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import Aclaracion, EstadoAclaracion
from app.routers import webhook
from app.services.aclaraciones import cerrar_ultima_duda_de, guardar_dudas

TEL = "573001234567"
OTRO = "573009999999"


def _duda(db, tel, texto="Franciely rutina"):
    return guardar_dudas(db, tel, [{"pregunta": "¿Qué concepto?", "texto_afectado": None}], "Mami",
                         mensaje_por_defecto=texto, mensaje_completo=True)[0]


def _payload(texto, wamid):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}]}}]}]}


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
    yield TestClient(app), fabrica
    app.dependency_overrides.clear()


def test_cierra_la_ultima_duda_de_esa_persona_y_deja_las_otras(db):
    a, b, ajena = _duda(db, TEL), _duda(db, TEL), _duda(db, OTRO)
    cerrada, siguen = cerrar_ultima_duda_de(db, TEL)
    assert cerrada.id == b.id and [x.id for x in siguen] == [a.id]
    assert db.get(Aclaracion, b.id).estado == EstadoAclaracion.RESUELTA
    assert db.get(Aclaracion, a.id).estado == EstadoAclaracion.PENDIENTE
    assert db.get(Aclaracion, ajena.id).estado == EstadoAclaracion.PENDIENTE      # la de otra persona no se toca


def test_sin_dudas_no_hace_nada(db):
    assert cerrar_ultima_duda_de(db, TEL) == (None, [])


def test_por_el_webhook_descartar_a_secas_cierra_y_avisa_las_que_siguen(http, monkeypatch):
    cliente, fabrica = http
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda *a, **k: pytest.fail("«Descartar» no debe llegar al modelo"))
    with fabrica() as s:
        viejas = [_duda(s, TEL).id, _duda(s, TEL).id]
    # fuera de la ventana de 10 min: se simula con fechas viejas
    with fabrica() as s:
        from datetime import datetime, timedelta, timezone
        for i in viejas:
            s.get(Aclaracion, i).timestamp = datetime.now(timezone.utc) - timedelta(days=3)
        s.commit()
    r = cliente.post("/webhook", json=_payload("Descartar", "d1")).json()
    assert f"✅ D{viejas[1]} cerrada" in r["respuesta"] and f"D{viejas[0]}" in r["respuesta"]
    with fabrica() as s:
        assert s.get(Aclaracion, viejas[1]).estado == EstadoAclaracion.RESUELTA
        assert s.get(Aclaracion, viejas[0]).estado == EstadoAclaracion.PENDIENTE


def test_descartar_sin_dudas_abiertas_sigue_como_mensaje_normal(http, monkeypatch):
    cliente, _ = http
    llamadas = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por, **k: llamadas.append(contenido) or {
                            "tipo": "ignorado", "contenido": "x", "uso": {}})
    cliente.post("/webhook", json=_payload("Descartar", "d2"))
    assert llamadas in ([], ["Descartar"])        # lo que hiciera antes: no se inventa una respuesta


def test_descartar_dentro_de_la_ventana_o_citando_cierra_todas_las_dudas_a_las_que_contesta(db):
    from app.services.agente import resolver_duda
    a, b = _duda(db, TEL), _duda(db, TEL)
    r = resolver_duda(db, a.id, "Descartar", telefono=TEL, reportado_por="Mami", implicita=True, otras=[b])
    assert r["status"] == "duda_cerrada" and f"D{a.id}" in r["mensaje_bot"] and f"D{b.id}" in r["mensaje_bot"]
    assert db.get(Aclaracion, a.id).estado == db.get(Aclaracion, b.id).estado == EstadoAclaracion.RESUELTA


def test_d_numero_descartar_sigue_cerrando_solo_esa(db):
    from app.services.agente import resolver_duda
    a, b = _duda(db, TEL), _duda(db, TEL)
    r = resolver_duda(db, a.id, "descartar", telefono=TEL, reportado_por="Mami", otras=[b])
    assert r["mensaje_bot"].startswith(f"✅ D{a.id} cerrada")
    assert db.get(Aclaracion, b.id).estado == EstadoAclaracion.PENDIENTE
