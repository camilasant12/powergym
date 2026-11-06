"""Varias propuestas pendientes por persona, sí/no con cita, dudas junto a la propuesta y respuesta implícita estricta."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import AccionPendiente, Aclaracion, EstadoAccionPendiente, EstadoAclaracion
from app.routers import webhook
from app.services import agente, agente_tools, confirmaciones
from app.services.aclaraciones import (
    aclaraciones_para_respuesta_implicita, guardar_aclaracion, parece_respuesta,
)
from app.services.confirmaciones import (
    acciones_de_la_cita, acciones_pendientes, guardar_accion_pendiente, procesar_respuesta_confirmacion,
    rechazar_con_correccion,
)

TEL = "573001234567"


@pytest.fixture(autouse=True)
def tool_falsa(monkeypatch):
    llamadas = []
    monkeypatch.setattr(confirmaciones, "ejecutar_tool",
                        lambda db, tool, args, mensaje_original: llamadas.append(args.get("n")) or {"ok": True})
    monkeypatch.setattr(confirmaciones, "describir_accion",
                        lambda tool, args, db=None: f"registrar {tool} #{args.get('n')}")
    monkeypatch.setattr(agente_tools, "describir_accion", lambda tool, args, db=None: f"registrar {tool} #{args.get('n')}")
    return llamadas


def _tres(db):
    return [guardar_accion_pendiente(db, TEL, "registrar_pago", {"n": i}, f"reporte {i}", "Betty") for i in (1, 2, 3)]


def test_una_propuesta_nueva_ya_no_expira_las_anteriores(db):
    _tres(db)
    assert len(acciones_pendientes(db, TEL)) == 3


def test_un_si_sin_cita_confirma_todas_en_orden(db, tool_falsa):
    _tres(db)
    r = procesar_respuesta_confirmacion(db, TEL, "Sí")
    assert tool_falsa == [1, 2, 3]
    assert r["tipo"] == "ejecutada" and r["registradas"] == 3 and "Listo: 3" in r["mensaje_bot"]
    assert acciones_pendientes(db, TEL) == []


def test_un_no_sin_cita_las_rechaza_todas(db, tool_falsa):
    _tres(db)
    r = procesar_respuesta_confirmacion(db, TEL, "no")
    assert r["tipo"] == "rechazada" and r["cantidad"] == 3 and tool_falsa == []
    assert acciones_pendientes(db, TEL) == []


def test_citando_una_solo_se_confirma_esa(db, tool_falsa):
    a, b, c = _tres(db)
    citadas = acciones_de_la_cita(db, TEL, "Voy a registrar registrar_pago #2. ¿Confirmas? (sí/no)")
    assert [x.id for x in citadas] == [b.id]
    procesar_respuesta_confirmacion(db, TEL, "sí", acciones=citadas)
    assert tool_falsa == [2]
    assert [x.id for x in acciones_pendientes(db, TEL)] == [a.id, c.id]


def test_citar_el_reporte_original_tambien_encuentra_la_propuesta(db):
    a, b, _ = _tres(db)
    assert [x.id for x in acciones_de_la_cita(db, TEL, "Reporte 1")] == [a.id]
    assert acciones_de_la_cita(db, TEL, "otra cosa") == []
    assert acciones_de_la_cita(db, TEL, None) == []


def test_si_una_falla_las_otras_se_registran_y_se_avisa(db, monkeypatch):
    _tres(db)

    def ejecutar(db_, tool, args, mensaje_original):
        if args["n"] == 2:
            raise ValueError("falta el monto")
        return {"ok": True}

    monkeypatch.setattr(confirmaciones, "ejecutar_tool", ejecutar)
    r = procesar_respuesta_confirmacion(db, TEL, "sí")
    assert r["registradas"] == 2 and r["fallidas"] == 1
    assert "⚠️" in r["mensaje_bot"] and "falta el monto" in r["mensaje_bot"]


# ---------- dudas junto a la propuesta
def _lote(dudas):
    return {"tipo": "lote_pendiente_confirmacion", "uso": {}, "contenido": {
        "acciones": [{"tool": "registrar_pago", "argumentos": {"n": 1}}], "dudas": dudas,
        "mensaje_original": "reporte", "reportado_por": "Betty"}}


def _manejar(db, r):
    return agente.manejar_resultado_agente(db, r, telefono=TEL, contenido="reporte", reportado_por="Betty")


def test_la_propuesta_trae_las_dudas_con_su_numero(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    monkeypatch.delenv("CONFIRMAR_ACCIONES", raising=False)
    r = _manejar(db, _lote([{"pregunta": "¿Quién es María?", "texto_afectado": "María"}]))
    d = db.query(Aclaracion).one()
    # la propuesta (sí/no) va en un mensaje y las dudas en otro, para no confundir
    assert "D" not in r["mensaje_bot"].replace("De", "") or f"D{d.id}" not in r["mensaje_bot"]
    assert "¿Quién es María?" not in r["mensaje_bot"] and "¿Confirmas" in r["mensaje_bot"]
    assert len(r["mensajes_extra"]) == 1
    assert f"D{d.id}: ¿Quién es María?" in r["mensajes_extra"][0] and "10 min" in r["mensajes_extra"][0]
    pendiente = db.query(AccionPendiente).one()
    assert pendiente.argumentos["dudas_ids"] == [d.id] and pendiente.argumentos["dudas"] == []


def test_rechazar_la_propuesta_cierra_sus_dudas(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    monkeypatch.delenv("CONFIRMAR_ACCIONES", raising=False)
    _manejar(db, _lote([{"pregunta": "¿Quién es María?", "texto_afectado": "María"}]))
    procesar_respuesta_confirmacion(db, TEL, "no")
    assert db.query(Aclaracion).one().estado == EstadoAclaracion.RESUELTA


def test_no_corrige_pero_contesta_la_duda_no_cancela_la_propuesta(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    monkeypatch.delenv("CONFIRMAR_ACCIONES", raising=False)
    _manejar(db, _lote([{"pregunta": "¿Quién es María?", "texto_afectado": "María"}]))
    assert rechazar_con_correccion(db, TEL, "No. cliente nueva") is None
    assert db.query(AccionPendiente).one().estado == EstadoAccionPendiente.ESPERANDO_CONFIRMACION


# ---------- respuesta implícita estricta
@pytest.mark.parametrize("texto", ["cliente nuevo", "No. cliente nueva", "Alguien nuevo", "50 mil mensualidad", "sí, es nueva",
                                   "Abono a su deuda", "Pagó mensualidad", "Fue un abono", "es una deuda"])
def test_parecen_respuesta(texto):
    assert parece_respuesta(texto)


@pytest.mark.parametrize("texto", [
    "Haider Marín abono $20.000 efectivo", "Galindo debe $6900 total", "Juan David Ortega pagó mensualidad",
    "Díana arias pago 3 días de rutina", "uno\ndos", "una frase muy larga " * 5, "",
])
def test_no_parecen_respuesta(texto):
    assert not parece_respuesta(texto)


def test_dudas_implicitas_una_sola_o_varias_del_mismo_reporte(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    a = guardar_aclaracion(db, TEL, "frag a", "¿a?", "Betty")
    assert [x.id for x in aclaraciones_para_respuesta_implicita(db, TEL)] == [a.id]
    b = guardar_aclaracion(db, TEL, "frag b", "¿b?", "Betty")
    assert [x.id for x in aclaraciones_para_respuesta_implicita(db, TEL)] == [a.id, b.id]


def test_con_dudas_de_reportes_distintos_se_toma_la_ultima(db, monkeypatch):
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
    a = guardar_aclaracion(db, TEL, "frag a", "¿a?", "Betty")
    b = guardar_aclaracion(db, TEL, "frag b", "¿b?", "Betty")
    a.timestamp = datetime.now(timezone.utc) - timedelta(minutes=2)
    db.commit()
    assert [x.id for x in aclaraciones_para_respuesta_implicita(db, TEL)] == [b.id]


def test_una_respuesta_implicita_no_reescribe_la_pregunta(db, monkeypatch):
    a = guardar_aclaracion(db, TEL, "Juan David Ortega pagó", "¿Es nuevo?", "Betty")
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion",
                        lambda *args, **k: {"tipo": "ambigua", "contenido": "pregunta mezclada con Haider", "uso": {}})
    r = agente.resolver_duda(db, a.id, "cliente nuevo", telefono=TEL, reportado_por="Betty",
                             implicita=True, reescribir_pregunta=False)
    db.refresh(a)
    assert a.pregunta_generada == "¿Es nuevo?" and r["status"] == "duda_pendiente"


# ---------- por el webhook
@pytest.fixture
def sqlite_app(monkeypatch):
    monkeypatch.delenv("WHATSAPP_ALLOWED_NUMBERS", raising=False)
    monkeypatch.delenv("WHATSAPP_EQUIPO", raising=False)
    monkeypatch.setenv("PREGUNTAR_DUDAS", "true")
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
        m["context"] = {"id": "q", "text": cita}
    return {"entry": [{"changes": [{"value": {"messages": [m]}}]}]}


def test_un_reporte_seguido_no_se_toma_como_respuesta_a_la_duda(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        guardar_aclaracion(db, TEL, "Juan David Ortega pagó", "¿Es nuevo?", "Betty")
    resolvieron, al_agente = [], []
    monkeypatch.setattr(webhook, "resolver_duda", lambda *a, **k: resolvieron.append(1))
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, t, reportado_por: al_agente.append(t) or {"tipo": "ignorado", "contenido": "x", "uso": {}})
    TestClient(app).post("/webhook", json=_payload("Haider Marín abono $20.000 efectivo", "w1"))
    assert resolvieron == [] and al_agente == ["Haider Marín abono $20.000 efectivo"]


def test_una_respuesta_corta_si_va_a_la_duda(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        a = guardar_aclaracion(db, TEL, "Juan David Ortega pagó", "¿Es nuevo?", "Betty")
        id_duda = a.id
    resolvieron = []
    monkeypatch.setattr(webhook, "resolver_duda",
                        lambda db, id_, *a, **k: resolvieron.append(id_) or {"status": "duda_pendiente", "mensaje_bot": "ok"})
    TestClient(app).post("/webhook", json=_payload("cliente nuevo", "w2"))
    assert resolvieron == [id_duda]


def test_un_si_por_el_webhook_confirma_las_tres(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _tres(db)
    TestClient(app).post("/webhook", json=_payload("sí", "w3"))
    with sqlite_app() as db:
        assert db.query(AccionPendiente).filter_by(estado=EstadoAccionPendiente.CONFIRMADA).count() == 3


def test_el_webhook_expone_los_mensajes_extra_para_el_gateway():
    from app.routers.webhook import _con_respuesta
    r = _con_respuesta({"status": "esperando_confirmacion", "mensaje_bot": "Entendí 1 operación", "mensajes_extra": ["❓ D1: ¿?"]})
    assert r["respuesta"] == "Entendí 1 operación" and r["respuesta_extra"] == ["❓ D1: ¿?"]
    assert "respuesta_extra" not in _con_respuesta({"status": "ignorado"})


# ---------- «Si» + texto debajo
from app.routers.webhook import _separar_confirmacion, _unir_previo


@pytest.mark.parametrize("texto,resto", [
    ("Si\nY Juan David es un cliente nuevo", "Y Juan David es un cliente nuevo"),
    ("Sí.\nHaider abonó 20 mil", "Haider abonó 20 mil"),
    ("ok\nGalindo debe 5000", "Galindo debe 5000"),
])
def test_si_con_texto_debajo_se_separa(texto, resto):
    assert _separar_confirmacion(texto) == ("sí", resto)


@pytest.mark.parametrize("texto", ["Si", "Sí, y Juan David es nuevo", "Si Juan David es nuevo", "Hola\nGalindo debe 5", "no\nGalindo", ""])
def test_lo_demas_no_se_separa(texto):
    assert _separar_confirmacion(texto) is None


def test_el_resultado_del_si_va_primero_y_lo_demas_como_mensaje_extra():
    r = _unir_previo("Listo: 2 operaciones registradas.", {"status": "esperando_confirmacion", "mensaje_bot": "Voy a registrar X. ¿Confirmas?"})
    assert r["respuesta"] == "Listo: 2 operaciones registradas." and r["respuesta_extra"] == ["Voy a registrar X. ¿Confirmas?"]
    assert _unir_previo(None, {"a": 1}) == {"a": 1}


def test_por_el_webhook_si_mas_texto_confirma_y_procesa_lo_demas(sqlite_app, monkeypatch):
    with sqlite_app() as db:
        _tres(db)
    recibidos = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, t, reportado_por: recibidos.append(t) or {"tipo": "ignorado", "contenido": "x", "uso": {}})
    r = TestClient(app).post("/webhook", json=_payload("Si\nY Juan David es un cliente nuevo", "w9")).json()
    assert recibidos == ["Y Juan David es un cliente nuevo"]
    assert "Listo: 3" in r["respuesta"]
    with sqlite_app() as db:
        assert db.query(AccionPendiente).filter_by(estado=EstadoAccionPendiente.CONFIRMADA).count() == 3


def test_el_comando_dudas_no_toca_la_tabla_local_de_pagos_con_supabase(db, monkeypatch):
    from app.services import gym
    from app.services.comandos import ComandoConocido, ejecutar_comando
    guardar_aclaracion(db, TEL, "frag", "¿Quién es?", "Betty")
    monkeypatch.setattr(gym, "usar_supabase", lambda: True)
    monkeypatch.setattr("app.services.pagos.get_pagos_pendientes_aclaracion",
                        lambda db: (_ for _ in ()).throw(AssertionError("no debe consultarse")))
    assert gym.pagos_pendientes_aclaracion(db) == []
    assert "¿Quién es?" in ejecutar_comando(db, ComandoConocido.PENDIENTES)
