"""La pregunta sale al momento y se puede contestar SIN «D<n>» durante 10 minutos; después, solo con D<n>."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import Aclaracion, EstadoAclaracion
from app.routers import webhook
from app.services import agente
from app.services.aclaraciones import (
    aclaracion_para_respuesta_implicita, formatear_preguntas, guardar_aclaracion,
)

TEL = "573001234567"


@pytest.fixture(autouse=True)
def entorno(monkeypatch):
    monkeypatch.delenv("WHATSAPP_ALLOWED_NUMBERS", raising=False)
    monkeypatch.delenv("WHATSAPP_EQUIPO", raising=False)
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "true")


def _duda(db, telefono=TEL, hace_min=1):
    a = guardar_aclaracion(db, telefono=telefono, mensaje_original="Sharith pagó mensualidad",
                           pregunta_generada="¿Cuál Sharith: Sáenz o Gómez?", reportado_por="Guillén")
    a.timestamp = datetime.now(timezone.utc) - timedelta(minutes=hace_min)
    db.commit()
    return a


def test_dentro_de_la_ventana_la_unica_duda_de_esa_persona_es_la_destinataria(db):
    a = _duda(db, hace_min=3)
    assert aclaracion_para_respuesta_implicita(db, TEL).id == a.id


def test_pasados_los_10_minutos_ya_no_se_adivina(db):
    _duda(db, hace_min=11)
    assert aclaracion_para_respuesta_implicita(db, TEL) is None


def test_con_dos_dudas_abiertas_hay_que_escribir_el_numero(db):
    _duda(db)
    _duda(db)
    assert aclaracion_para_respuesta_implicita(db, TEL) is None


def test_la_duda_de_otra_persona_no_cuenta(db):
    _duda(db, telefono="573009999999")
    assert aclaracion_para_respuesta_implicita(db, TEL) is None


def test_una_duda_ya_resuelta_no_cuenta(db):
    a = _duda(db)
    a.estado = EstadoAclaracion.RESUELTA
    db.commit()
    assert aclaracion_para_respuesta_implicita(db, TEL) is None


def test_sin_preguntar_dudas_no_hay_respuesta_implicita(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "false")
    _duda(db)
    assert aclaracion_para_respuesta_implicita(db, TEL) is None


def test_la_ventana_se_configura(db, monkeypatch):
    monkeypatch.setenv("ACLARACION_VENTANA_MINUTOS", "2")
    _duda(db, hace_min=3)
    assert aclaracion_para_respuesta_implicita(db, TEL) is None


def test_la_pregunta_dice_cuanto_tiempo_hay(db):
    a = _duda(db)
    texto = formatear_preguntas([a])
    assert "10 min" in texto and f"D{a.id} <respuesta>" in texto and "¿Cuál Sharith" in texto


# --- por el webhook real -----------------------------------------------------------------------
def _payload(texto, wamid):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}]}}]}]}


def _accion():
    return {"tipo": "accion_pendiente_confirmacion", "uso": {}, "contenido": {
        "tool": "registrar_pago", "argumentos": {"monto_total": 50000}, "mensaje_original": "Sharith Sáenz mensualidad",
        "reportado_por": "Guillén"}}


@pytest.fixture
def sqlite_app():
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


def test_contestar_sin_numero_resuelve_la_duda(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _duda(db)
    textos = []
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion",
                        lambda db, aclaracion, texto, reportado_por: textos.append(texto) or _accion())
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "Voy a registrar... ¿Confirmas? (sí/no)")
    r = TestClient(app).post("/webhook", json=_payload("Sharith Sáenz", "w1")).json()
    with sqlite_app() as db:
        # la duda se cierra al confirmar la propuesta, no al contestarla
        assert db.query(Aclaracion).one().estado == EstadoAclaracion.PENDIENTE
    assert textos == ["Sharith Sáenz"] and r["status"] == "esperando_confirmacion"


def test_si_no_era_la_respuesta_el_mensaje_sigue_como_nuevo_y_la_duda_queda(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _duda(db)
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion",
                        lambda db, aclaracion, texto, reportado_por: {"tipo": "ignorado", "contenido": "otra cosa", "uso": {}})
    nuevos = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: nuevos.append(contenido) or {"tipo": "ignorado", "contenido": "x", "uso": {}})
    TestClient(app).post("/webhook", json=_payload("Pedro pagó semana", "w2"))
    with sqlite_app() as db:
        assert db.query(Aclaracion).one().estado == EstadoAclaracion.PENDIENTE
    assert nuevos == ["Pedro pagó semana"]


def test_pasada_la_ventana_el_mensaje_va_directo_al_agente(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _duda(db, hace_min=15)
    llamado = []
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda *a, **k: llamado.append(1))
    nuevos = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: nuevos.append(contenido) or {"tipo": "ignorado", "contenido": "x", "uso": {}})
    # «Sharith Sáenz» es un cliente: un nombre suelto no es charla, se manda al modelo
    monkeypatch.setattr(webhook.gym, "buscar_cliente", lambda db, nombre, umbral=80: [object()])
    TestClient(app).post("/webhook", json=_payload("Sharith Sáenz", "w3"))
    assert llamado == [] and nuevos == ["Sharith Sáenz"]


def test_el_numero_explicito_sigue_funcionando_despues_de_la_ventana(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        a = _duda(db, hace_min=45)
        id_duda = a.id
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda db, aclaracion, texto, reportado_por: _accion())
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "¿Confirmas? (sí/no)")
    r = TestClient(app).post("/webhook", json=_payload(f"D{id_duda} Sharith Sáenz", "w4")).json()
    assert r["status"] == "esperando_confirmacion"
