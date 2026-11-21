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
    assert response.json() == {"status": "consulta_resuelta", "resultado": "ok", "respuesta": "ok", "reaccion": None}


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


def _mensaje(numero, texto, wamid):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": wamid, "from": numero, "type": "text",
        "timestamp": "1788048000", "text": {"body": texto},
    }]}}]}]}


def test_admin_confirma_lo_de_otro_y_un_no_admin_no(monkeypatch):
    """Betty (admin) puede confirmar lo que reportó Guillén; Nana (no admin) no."""
    from app.services import confirmaciones
    from app.models.models import AccionPendiente, EstadoAccionPendiente
    from app.services.confirmaciones import guardar_accion_pendiente

    guillen, betty, nana = "573001111111", "573002222222", "573003333333"
    monkeypatch.setenv("WHATSAPP_ADMINS", betty)
    monkeypatch.setenv("WHATSAPP_EQUIPO", f"{guillen}:Guillén,{betty}:Betty,{nana}:Nana")
    ejecutadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool",
                        lambda db, tool, args, mensaje_original: ejecutadas.append(tool) or {"ok": True})
    # "sí" de Nana va al agente como cualquier mensaje; que no llame a la API real
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: {"tipo": "ignorado", "contenido": "charla", "uso": {}})

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        with session_factory() as db:
            yield db

    with session_factory() as db:
        guardar_accion_pendiente(db, telefono=guillen, tool="registrar_pago",
                                 argumentos={"monto": 50000}, mensaje_original="Juan pagó",
                                 reportado_por="Guillén")

    app.dependency_overrides[get_db] = override_get_db
    try:
        cliente = TestClient(app)
        de_nana = cliente.post("/webhook", json=_mensaje(nana, "sí", "wamid.N1")).json()
        with session_factory() as db:
            tras_nana = db.query(AccionPendiente).one().estado
        de_betty = cliente.post("/webhook", json=_mensaje(betty, "sí", "wamid.B1")).json()
        with session_factory() as db:
            tras_betty = db.query(AccionPendiente).one().estado
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)

    assert de_nana["respuesta"] is None                              # Nana no puede confirmar lo de Guillén
    assert tras_nana == EstadoAccionPendiente.ESPERANDO_CONFIRMACION
    assert de_betty["status"] == "accion_ejecutada"
    assert "confirmado por Betty" in de_betty["respuesta"]
    assert tras_betty == EstadoAccionPendiente.CONFIRMADA
    assert ejecutadas == ["registrar_pago"]


def _app_con_sqlite():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    return engine, session_factory


def test_la_charla_no_toca_una_duda_abierta(monkeypatch):
    """Antes el siguiente mensaje de quien tenía una duda se tomaba como su respuesta. Ahora solo "D<n> ..."."""
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: {"tipo": "ignorado", "contenido": "charla", "uso": {}})
    engine, session_factory = _app_con_sqlite()
    with session_factory() as db:
        guardar_aclaracion(db, telefono="573001234567", mensaje_original="Camilo pagó",
                           pregunta_generada="¿Cuánto pagó Camilo?", reportado_por="Guillén")
    try:
        r = TestClient(app).post("/webhook", json=_mensaje("573001234567", "jajaja ya voy para allá", "wamid.C1")).json()
        with session_factory() as db:
            estado = db.query(Aclaracion).one().estado
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert r["respuesta"] is None
    assert estado == EstadoAclaracion.PENDIENTE


def test_responder_una_duda_por_su_numero(monkeypatch):
    from app.services import agente
    monkeypatch.setenv("CONFIRMAR_ACCIONES", "true")
    monkeypatch.setattr(agente, "formatear_confirmacion", lambda *a, **k: "Voy a registrar. ¿Confirmas? (sí/no)")
    respuestas = iter([
        {"tipo": "ambigua", "contenido": "¿Y el concepto?", "uso": {}},
        {"tipo": "accion_pendiente_confirmacion", "uso": {}, "contenido": {
            "tool": "registrar_pago", "argumentos": {"monto_total": 50000},
            "mensaje_original": "Camilo pagó 50 mensualidad", "reportado_por": "573001234567"}},
    ])
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion", lambda db, aclaracion, texto, reportado_por: next(respuestas))
    engine, session_factory = _app_con_sqlite()
    with session_factory() as db:
        guardar_aclaracion(db, telefono="573009999999", mensaje_original="Camilo pagó",
                           pregunta_generada="¿Cuánto pagó Camilo?", reportado_por="Guillén")
    try:
        c = TestClient(app)
        # lo puede responder cualquiera del grupo, y se identifica por el número, no por quién escribe
        primera = c.post("/webhook", json=_mensaje("573001234567", "D1 50 mil", "wamid.D1")).json()
        with session_factory() as db:
            tras_primera = db.query(Aclaracion).one().estado
        segunda = c.post("/webhook", json=_mensaje("573001234567", "D1 mensualidad", "wamid.D2")).json()
        with session_factory() as db:
            tras_segunda = db.query(Aclaracion).one().estado
        inexistente = c.post("/webhook", json=_mensaje("573001234567", "D77 hola", "wamid.D3")).json()
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert primera["respuesta"].startswith("D1 sigue pendiente: ¿Y el concepto?")
    assert tras_primera == EstadoAclaracion.PENDIENTE
    assert segunda["status"] == "esperando_confirmacion" and "¿Confirmas?" in segunda["respuesta"]
    assert tras_segunda == EstadoAclaracion.PENDIENTE      # se cierra al confirmar la propuesta, no antes
    assert "No encuentro la duda D77" in inexistente["respuesta"]


def test_anular_un_pago_desde_el_grupo(monkeypatch):
    from decimal import Decimal
    from app.models.models import EstadoPago, MetodoPago, Pago
    guillen, nana = "573001111111", "573003333333"
    monkeypatch.setenv("WHATSAPP_EQUIPO", f"{guillen}:Guillén,{nana}:Nana")
    engine, session_factory = _app_con_sqlite()
    with session_factory() as db:
        db.add(Pago(monto_total=Decimal("50000"), metodo_pago=MetodoPago.EFECTIVO, reportado_por="Guillén",
                    mensaje_original="pagó"))
        db.commit()
    try:
        c = TestClient(app)
        de_nana = c.post("/webhook", json=_mensaje(nana, "anular P1", "wamid.A1")).json()
        with session_factory() as db:
            tras_nana = db.get(Pago, 1).estado
        de_guillen = c.post("/webhook", json=_mensaje(guillen, "anular P1", "wamid.A2")).json()
        with session_factory() as db:
            tras_guillen = db.get(Pago, 1).estado
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert "solo esa persona o un admin" in de_nana["respuesta"] and tras_nana == EstadoPago.CONFIRMADO
    assert "Anulé P1" in de_guillen["respuesta"] and tras_guillen == EstadoPago.ANULADO


def test_audio_se_guarda_y_el_bot_avisa_que_no_entiende(monkeypatch):
    """Un audio no se entiende: queda guardado y el bot avisa por texto (sin llamar al agente)."""
    def no_debe_llamarse(*a, **k):
        raise AssertionError("un audio no debe llegar al agente")
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente", no_debe_llamarse)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        with session_factory() as db:
            yield db

    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "id": "AUD1", "from": "573001234567", "type": "audio", "timestamp": "1788048000", "audio": {}}]}}]}]}
    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).post("/webhook", json=payload)
        with session_factory() as db:
            assert db.query(MensajeRaw).one().tipo == "audio"
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)

    assert response.json() == {"status": "audio_sin_procesar", "reaccion": None,
                               "respuesta": "Si este audio reporta algo, escríbelo. No entiendo audios."}


def test_imagen_se_guarda_y_el_bot_pide_que_la_escriban(monkeypatch):
    """Una foto (¿comprobante?) no se lee: queda guardada, el bot pide los datos escritos y no llama al agente."""
    def no_debe_llamarse(*a, **k):
        raise AssertionError("una imagen no debe llegar al agente")
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente", no_debe_llamarse)

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    def override_get_db():
        with session_factory() as db:
            yield db

    payload = {"entry": [{"changes": [{"value": {"messages": [{
        "id": "IMG1", "from": "573001234567", "type": "image", "timestamp": "1788048000", "image": {}}]}}]}]}
    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).post("/webhook", json=payload)
        with session_factory() as db:
            assert db.query(MensajeRaw).one().tipo == "image"
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)

    r = response.json()
    assert r["status"] == "imagen_sin_procesar" and r["reaccion"] is None
    assert "No entiendo imágenes" in r["respuesta"] and "quién pagó, cuánto" in r["respuesta"]
