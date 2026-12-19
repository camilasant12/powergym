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
    Transferencia, aplicar_transferencia, consumir_las_nombradas, contexto_de_transferencias, mismo_nombre,
    cita_un_aviso, recordar,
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
    "2 aguas que debía", "Pedro debe 2 aguas",
])
def test_lo_que_solo_habla_de_productos_se_omite(texto):
    assert quitar_productos(texto) == ""


@pytest.mark.parametrize("texto", [
    "Juan Pablo Ordóñez paga mensualidad por qr, cliente nuevo", "Mateo rutina 5000", "Ana Narváez quincena",
    "Karen pagó semana",
    "anular P45", "Camila pagó 50.000 de mensualidad", "Laura Gómez, la barra olímpica 20 mil",
])
def test_lo_que_trae_un_plan_la_rutina_o_una_deuda_o_no_es_producto_se_queda(texto):
    assert quitar_productos(texto) == texto


@pytest.mark.parametrize("texto,esperado", [
    ("Rutina y un Gatorade", "Rutina"),
    ("Una rutina + Gatorade", "Una rutina"),
    ("Rutina cliente nuevo y Gatorade", "Rutina cliente nuevo"),
    ("Mateo rutina 5000 y 2 aguas", "Mateo rutina 5000"),
    ("Gatorade y rutina", "rutina"),
    ("Mensualidad más agua, 53 mil", "Mensualidad, 53 mil"),
    ("Pedro abonó 20.000 y 2 aguas", "Pedro abonó 20.000"),
    ("Natalia Afanador pago mes y un gatorade", "Natalia Afanador pago mes"),
    ("Natalia Afanador pago mensual y 2 aguas", "Natalia Afanador pago mensual"),
])

def test_en_una_linea_mixta_solo_se_quita_el_pedazo_del_producto(texto, esperado):
    assert quitar_productos(texto) == esperado


def test_un_plan_del_catalogo_cuenta_como_plan():
    assert quitar_productos("Ana pagó el pase diario y un gatorade") == ""
    assert quitar_productos("Ana pagó el pase diario y un gatorade", planes_extra=["Pase diario"]) == "Ana pagó el pase diario"


def test_los_nombres_de_producto_del_catalogo_tambien_cuentan():
    assert quitar_productos("Burner") == "Burner"                       # sin el catálogo no se conoce
    assert quitar_productos("Burner", ["Burner"]) == ""
    assert quitar_productos("Botella de agua\nBurner\nCreatina", ["Burner"]) == ""
    assert quitar_productos("Ana rutina y 2 burner", ["Burner"]) == "Ana rutina"


def test_en_un_reporte_solo_se_quitan_las_lineas_de_productos():
    texto = "Reporte de la mañana\n2 aguas QR\nDeysy Hoyos mensualidad efectivo\n1 gatorade 2500\nKaren rutina 5000"
    assert quitar_productos(texto) == "Reporte de la mañana\nDeysy Hoyos mensualidad efectivo\nKaren rutina 5000"
    texto2 = texto.replace("Karen rutina 5000", "Karen rutina 5000 y un gatorade")
    assert quitar_productos(texto2) == "Reporte de la mañana\nDeysy Hoyos mensualidad efectivo\nKaren rutina 5000"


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


# --- método TRANSFERENCIA cuando la operación es de quien transfirió ------------------------------------------
FRANCIELY = {"nombre": "Franciely Gilleny Cuache Fernandez", "monto": 9500, "cuando": ""}


Transferencia_100K = {"nombre": "Camila Santos", "monto": 100000, "cuando": ""}


def _pago(nombre, metodo="EFECTIVO", total=5000):
    return {"tool": "registrar_pago", "argumentos": {
        "cliente_nombre": nombre, "metodo_pago": metodo, "monto_total": total,
        "lineas": [{"tipo": "SERVICE_PAYMENT", "monto": total}]}}


def _nombre(args):
    return args.get("cliente_nombre")


def test_la_operacion_de_quien_transfirio_queda_por_transferencia():
    accion = _pago("Franciely Cuache")
    c = aplicar_transferencia(accion, "accion_pendiente_confirmacion", "Rutina", [FRANCIELY], _nombre)
    assert accion["argumentos"]["metodo_pago"] == "TRANSFERENCIA"
    assert c is True


def test_si_dijeron_efectivo_se_respeta():
    accion = _pago("Franciely Cuache")
    aplicar_transferencia(accion, "accion_pendiente_confirmacion", "Franciely rutina efectivo", [FRANCIELY], _nombre)
    assert accion["argumentos"]["metodo_pago"] == "EFECTIVO"


def test_el_pago_de_otra_persona_no_se_toca():
    accion = _pago("Marly Vargas")
    assert aplicar_transferencia(accion, "accion_pendiente_confirmacion", "Marly Vargas rutina", [FRANCIELY], _nombre) is False
    assert accion["argumentos"]["metodo_pago"] == "EFECTIVO"


def test_un_metodo_ya_dicho_no_se_cambia_pero_si_se_reconoce_la_transferencia():
    accion = _pago("Franciely Cuache", metodo="NEQUI")
    c = aplicar_transferencia(accion, "accion_pendiente_confirmacion", "Franciely rutina nequi", [FRANCIELY], _nombre)
    assert accion["argumentos"]["metodo_pago"] == "NEQUI" and c is True


def test_en_un_lote_solo_cambia_la_operacion_de_quien_transfirio():
    lote = {"acciones": [_pago("Marly Vargas"), _pago("Franciely Cuache")], "dudas": []}
    aplicar_transferencia(lote, "lote_pendiente_confirmacion", "Marly rutina. Franciely rutina", [FRANCIELY], _nombre)
    assert [a["argumentos"]["metodo_pago"] for a in lote["acciones"]] == ["EFECTIVO", "TRANSFERENCIA"]


def test_nombres_del_banco_y_del_cliente_se_reconocen():
    assert mismo_nombre("Santiago Díaz Tobarias", "Miguel Santiago Tobaria Diaz")
    assert mismo_nombre("Juan Pablo Ordóñez", "Juan Pablo Ordonez Linares")
    assert not mismo_nombre("Marly Vargas", "Franciely Cuache")
    assert not mismo_nombre("Juan Pérez", "Juan Gómez")


def test_citando_el_aviso_todas_las_operaciones_del_mensaje_son_por_transferencia():
    # Chelsea transfirió y pagó por ella y por su amiga: cada pago es aparte, y los dos quedan por transferencia
    lote = {"acciones": [_pago("Camila Santos", total=50000), _pago("Laura Pérez", total=50000)], "dudas": []}
    assert aplicar_transferencia(lote, "lote_pendiente_confirmacion", "Camila mensualidad y Laura mensualidad",
                                 [Transferencia_100K], _nombre, cita_aviso=True)
    assert [a["argumentos"]["metodo_pago"] for a in lote["acciones"]] == ["TRANSFERENCIA", "TRANSFERENCIA"]


def test_sin_citar_solo_cambia_el_de_quien_transfirio_y_el_otro_queda_en_efectivo():
    lote = {"acciones": [_pago("Camila Santos", total=50000), _pago("Laura Pérez", total=50000)], "dudas": []}
    aplicar_transferencia(lote, "lote_pendiente_confirmacion", "Camila mensualidad y Laura mensualidad",
                          [Transferencia_100K], _nombre)
    assert [a["argumentos"]["metodo_pago"] for a in lote["acciones"]] == ["TRANSFERENCIA", "EFECTIVO"]


def test_citando_el_aviso_pero_diciendo_efectivo_se_respeta_el_efectivo():
    accion = _pago("Laura Pérez", total=50000)
    aplicar_transferencia(accion, "accion_pendiente_confirmacion", "Laura mensualidad efectivo", [], _nombre, cita_aviso=True)
    assert accion["argumentos"]["metodo_pago"] == "EFECTIVO"


def test_el_monto_de_la_transferencia_no_cambia_nada():
    accion = _pago("Camila Santos", total=50000)
    aplicar_transferencia(accion, "accion_pendiente_confirmacion", "Camila mensualidad", [Transferencia_100K], _nombre)
    assert accion["argumentos"]["monto_total"] == 50000 and accion["argumentos"]["lineas"][0]["monto"] == 50000


def test_cita_un_aviso():
    assert cita_un_aviso("💸 Llegó una transferencia de Camila Santos por $100.000 (19/12 a las 10:00).")
    assert not cita_un_aviso("Hola") and not cita_un_aviso(None)


def test_por_el_webhook_rutina_y_gatorade_tras_una_transferencia(cliente_http, monkeypatch):
    recordar(Transferencia("FRANCIELY GILLENY CUACHE FERNANDEZ", 9500, "3560", AHORA))
    vistos = {}

    def falso(db, contenido, reportado_por, contexto_extra=None):
        vistos["texto"], vistos["nota"] = contenido, contexto_extra
        return {"tipo": "accion_pendiente_confirmacion", "uso": {}, "contenido": {
            **_pago("Franciely Gilleny Cuache Fernandez"), "mensaje_original": contenido, "reportado_por": "Nana"}}

    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente", falso)
    monkeypatch.setattr(webhook, "manejar_resultado_agente", lambda db, r, **k: {
        "status": "esperando_confirmacion",
        "mensaje_bot": f"Voy a registrar un pago de $5.000 por {r['contenido']['argumentos']['metodo_pago']}. ¿Confirmas? (sí/no)"})
    r = cliente_http.post("/webhook", json=_payload("Rutina y un Gatorade", "x1")).json()
    assert vistos["texto"] == "Rutina"                      # el modelo no ve el Gatorade
    assert "Franciely Gilleny Cuache Fernandez" in vistos["nota"]
    # misma frase de siempre: sin cláusulas sobre montos de la transferencia ni de productos
    assert r["respuesta"] == "Voy a registrar un pago de $5.000 por TRANSFERENCIA. ¿Confirmas? (sí/no)"
