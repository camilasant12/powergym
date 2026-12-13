"""Productos (agua, gatorade, proteínas…) se omiten antes del modelo; y una transferencia recién avisada
le da el nombre a la respuesta «cliente nuevo, mensualidad» (ventana de 10 min o aviso citado)."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.routers import webhook
from app.services import fechas, transferencias
from app.services.aclaraciones import quitar_productos
from app.services.transferencias import (
    Transferencia, consumir_las_nombradas, contexto_de_transferencias, recordar,
)

TEL = "573001234567"
AHORA = datetime(2026, 12, 10, 16, 21, tzinfo=fechas.ZONA_HORARIA)
JUAN = Transferencia(nombre="JUAN PABLO ORDONEZ LINARES", monto=50000, cuenta="3560", momento=AHORA)


@pytest.fixture(autouse=True)
def limpio():
    transferencias._RECIENTES.clear()
    yield
    transferencias._RECIENTES.clear()


# --- 1) productos: se quitan las líneas que solo hablan de eso ---------------------------------------------
@pytest.mark.parametrize("texto", [
    "2 aguas qr", "1 gatorade 2500", "Camila compró una creatina por nequi", "Vendí proteína 80 mil",
    "agua y gatorade", "SPEED 2500 efectivo", "Pagó 9.500 de bebidas", "pre entreno 60 mil", "Aguas 500",
])
def test_lo_que_solo_habla_de_productos_se_omite(texto):
    assert quitar_productos(texto) == ""


@pytest.mark.parametrize("texto", [
    "Juan Pablo Ordóñez paga mensualidad por qr, cliente nuevo", "Mateo rutina 5000", "Ana Narváez quincena",
    "Pedro debe 2 aguas", "Pedro abonó 5000 de las aguas", "Mensualidad más agua, 53 mil", "Karen pagó semana",
    "anular P45", "Camila pagó 50.000 de mensualidad", "Laura Gómez, la barra olímpica 20 mil",
])
def test_lo_que_trae_un_plan_la_rutina_o_una_deuda_o_no_es_producto_se_queda(texto):
    assert quitar_productos(texto) == texto


def test_en_un_reporte_solo_se_quitan_las_lineas_de_productos():
    texto = "Reporte de la mañana\n2 aguas QR\nDeysy Hoyos mensualidad efectivo\n1 gatorade 2500\nKaren rutina 5000"
    assert quitar_productos(texto) == "Reporte de la mañana\nDeysy Hoyos mensualidad efectivo\nKaren rutina 5000"


# --- por el webhook ------------------------------------------------------------------------------------------
def _payload(texto, wamid, citado=None):
    msg = {"id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}
    if citado:
        msg["context"] = {"text": citado}
    return {"entry": [{"changes": [{"value": {"messages": [msg]}}]}]}


@pytest.fixture
def cliente_http(monkeypatch):
    for v in ("WHATSAPP_ALLOWED_NUMBERS", "WHATSAPP_EQUIPO", "FILTRAR_CHARLA", "OMITIR_PRODUCTOS"):
        monkeypatch.delenv(v, raising=False)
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


def _espia(monkeypatch):
    llamadas = []

    def falso(db, contenido, reportado_por, contexto_extra=None):
        llamadas.append((contenido, contexto_extra))
        return {"tipo": "ignorado", "contenido": "x", "uso": {}}

    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente", falso)
    return llamadas


def test_un_mensaje_de_productos_no_llega_al_modelo_ni_el_bot_contesta(cliente_http, monkeypatch):
    llamadas = _espia(monkeypatch)
    r = cliente_http.post("/webhook", json=_payload("2 aguas y un gatorade por qr", "p1")).json()
    assert llamadas == [] and r["status"] == "ignorado" and r["respuesta"] is None


def test_en_un_reporte_el_modelo_recibe_solo_lo_que_no_es_producto(cliente_http, monkeypatch):
    llamadas = _espia(monkeypatch)
    cliente_http.post("/webhook", json=_payload("Beatriz Galeano pagó 50.000 de mensualidad\n3 aguas qr", "p2"))
    assert llamadas == [("Beatriz Galeano pagó 50.000 de mensualidad", None)]


def test_el_filtro_de_productos_se_puede_apagar(cliente_http, monkeypatch):
    monkeypatch.setenv("OMITIR_PRODUCTOS", "false")
    llamadas = _espia(monkeypatch)
    cliente_http.post("/webhook", json=_payload("2 aguas qr", "p3"))
    assert [c for c, _ in llamadas] == ["2 aguas qr"]


# --- 2) la transferencia recién avisada da el nombre --------------------------------------------------------
def test_sin_avisos_recientes_no_hay_nota():
    assert contexto_de_transferencias(ahora=AHORA) is None


def test_dentro_de_la_ventana_la_nota_trae_el_nombre_y_el_monto():
    recordar(JUAN, ahora=AHORA)
    nota = contexto_de_transferencias(ahora=AHORA + timedelta(minutes=3))
    assert "Juan Pablo Ordonez Linares" in nota and "$50.000" in nota and "hace 3 min" in nota


def test_pasada_la_ventana_ya_no_hay_nota():
    recordar(JUAN, ahora=AHORA)
    assert contexto_de_transferencias(ahora=AHORA + timedelta(minutes=11)) is None


def test_varias_transferencias_se_listan():
    recordar(JUAN, ahora=AHORA)
    recordar(Transferencia("FRANCIELY CUACHE", 9500, "3560", AHORA), ahora=AHORA)
    nota = contexto_de_transferencias(ahora=AHORA)
    assert "1) Juan Pablo" in nota and "2) Franciely Cuache" in nota and "pregunta cuál" in nota


def test_citar_el_aviso_da_el_nombre_aunque_hayan_pasado_horas():
    cita = "💸 Llegó una transferencia de Joel Angel Vera Herrera por $28.000 (12/12 a las 18:57). ¿A qué corresponde?"
    nota = contexto_de_transferencias(ahora=AHORA, cita=cita)
    assert "Joel Angel Vera Herrera" in nota and "$28.000" in nota


def test_se_olvida_la_transferencia_que_la_propuesta_ya_nombra():
    recordar(JUAN, ahora=AHORA)
    recordar(Transferencia("FRANCIELY CUACHE", 9500, "3560", AHORA), ahora=AHORA)
    consumir_las_nombradas("Voy a registrar un pago de $50.000 de Juan Pablo Ordóñez (cliente nuevo) por QR", ahora=AHORA)
    nota = contexto_de_transferencias(ahora=AHORA)
    assert "Franciely" in nota and "Juan Pablo" not in nota


def test_el_modelo_recibe_la_nota_solo_dentro_de_la_ventana(cliente_http, monkeypatch):
    llamadas = _espia(monkeypatch)
    cliente_http.post("/webhook", json=_payload("Beatriz Galeano pagó 50.000", "t0"))
    assert llamadas[-1][1] is None                       # sin transferencia reciente: todo igual que antes
    recordar(JUAN)                                       # ahora (hora real: dentro de la ventana)
    cliente_http.post("/webhook", json=_payload("Cliente nuevo, mensualidad por qr. Celular 3142223314", "t1"))
    contenido, nota = llamadas[-1]
    assert contenido == "Cliente nuevo, mensualidad por qr. Celular 3142223314"   # el texto NO lleva la nota
    assert "Juan Pablo Ordonez Linares" in nota


def test_el_aviso_del_router_queda_recordado(monkeypatch):
    monkeypatch.setenv("CUENTA_GIMNASIO", "3560")
    monkeypatch.setenv("TRANSFERENCIA_MAX_HORAS", "100000")
    correo = ("Bancolombia: MARIA, recibiste una transferencia de JOEL ANGEL VERA HERRERA por $28,000.00 en tu cuenta "
              "*3560 conectada a la llave @x el 12/12/26 a las 18:57. Dudas al 018000912345")
    r = TestClient(app).post("/transferencias/leer", json={"texto": correo}).json()
    assert r["respuesta"].startswith("💸 Llegó una transferencia de Joel Angel Vera Herrera")
    assert "Joel Angel Vera Herrera" in contexto_de_transferencias(ahora=fechas.ahora())
