"""Arreglos del 21-nov tras las primeras pruebas en el grupo real:
búsqueda por nombre contenido, «sí» que confirma el nombre, dudas con el mensaje completo y filtro de charla."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import Aclaracion
from app.routers import webhook
from app.services.agente import _nombre_ya_confirmado
from app.services.aclaraciones import guardar_dudas, parece_reporte_o_consulta
from app.services.clientes import ids_parecidos

TEL = "573001234567"
CONCEPTOS = ["Mensualidad", "Rutina", "Semana", "Agua"]


# --- búsqueda: lo escrito contenido en UN solo cliente es ese cliente ------------------------------
def test_santiago_diaz_es_santiago_diaz_tobarias_aunque_haya_otros_santiago():
    nombres = {1: "Santiago Díaz Tobarias", 2: "Santiago Pérez", 3: "Santiago Rojas", 4: "Diana Díaz"}
    assert ids_parecidos(nombres, "Santiago Díaz") == {1}


def test_con_dos_que_lo_contienen_sigue_siendo_ambiguo():
    nombres = {1: "Santiago Díaz Tobarias", 2: "Santiago Díaz Pardo", 3: "Laura Gómez"}
    assert ids_parecidos(nombres, "Santiago Díaz") == {1, 2}


def test_mariana_mendez_es_la_unica_mariana_villafrades_mendez():
    nombres = {1: "Mariana Villafrades Méndez", 2: "Mariana López", 3: "Pedro Méndez"}
    assert ids_parecidos(nombres, "Mariana Méndez") == {1}


def test_el_nombre_exacto_sigue_ganando():
    nombres = {1: "Iván David", 2: "Juan David Ortega"}
    assert ids_parecidos(nombres, "Iván David") == {1}


# --- «sí» o el nombre completo confirman a la persona (no se vuelve a preguntar) ---------------------
def _texto(pregunta, respuesta):
    return (f'Mensaje original: "Rutina de Mariana Méndez"\nPregunta que se hizo: "{pregunta}"\n'
            f'Respuesta recibida: "{respuesta}"')


PREGUNTA = "¿Cuál es Mariana Méndez? ¿Mariana Villafrades Méndez o es otra persona?"


@pytest.mark.parametrize("respuesta", ["Si", "Sí, ese", "ella", "Mariana Villafrades Méndez", "si es ella"])
def test_la_respuesta_confirma_el_nombre(respuesta):
    assert _nombre_ya_confirmado(_texto(PREGUNTA, respuesta), "Mariana Villafrades Méndez")


def test_un_si_a_otra_pregunta_no_confirma_el_nombre():
    # la pregunta no nombraba a la persona: un «sí» no prueba nada sobre quién es
    assert not _nombre_ya_confirmado(_texto("¿Fue un abono o una deuda?", "Si"), "Mariana Villafrades Méndez")


def test_otra_persona_no_confirma():
    assert not _nombre_ya_confirmado(_texto(PREGUNTA, "Mariana López"), "Mariana Villafrades Méndez")


def test_un_mensaje_sin_respuesta_recibida_no_cuenta():
    assert not _nombre_ya_confirmado("Rutina de Mariana Méndez", "Mariana Villafrades Méndez")


def test_la_pregunta_del_programa_sigue_valiendo():
    texto = ('Mensaje original: "Juliana pagó"\nPregunta que se hizo: "Escribieron «Juliana» y encontré a X"\n'
             'Respuesta recibida: "sí"')
    assert _nombre_ya_confirmado(texto)


# --- la duda guarda el mensaje ENTERO cuando no se propuso nada ----------------------------------------
def test_la_duda_guarda_el_mensaje_completo(db):
    dudas = [{"pregunta": "¿Fue abono o deuda?", "texto_afectado": "abonó el 19 de noviembre"}]
    completo = "Diana Arias abonó el 19 de noviembre 5.000"
    [a] = guardar_dudas(db, TEL, dudas, "Nana", mensaje_por_defecto=completo, mensaje_completo=True)
    assert a.mensaje_original == completo


def test_con_una_propuesta_en_marcha_se_guarda_solo_el_fragmento(db):
    dudas = [{"pregunta": "¿Quién?", "texto_afectado": "Laura"}]
    [a] = guardar_dudas(db, TEL, dudas, "Nana", mensaje_por_defecto="Ana 50 mil y Laura")
    assert a.mensaje_original == "Laura"


# --- filtro de charla -------------------------------------------------------------------------------
@pytest.mark.parametrize("texto", [
    "Se apuntó a final de año", "La patrona va a empezar a ir", "A entrenar", "Yo creo que sí",
    "Casi nunca es tarde pa empezar", "jajaja ya voy para allá", "gracias",
])
def test_la_charla_no_pasa(texto):
    assert not parece_reporte_o_consulta(texto, CONCEPTOS)


@pytest.mark.parametrize("texto", [
    "Beatriz Galeano pagó 50.000", "Diana Arias abonó 5000", "Rutina de Mariana Méndez",
    "¿Cuándo se le vence a Santiago Díaz?", "cuando vence Laura", "Ana mensualidad", "Juan debe plata",
    "pago por nequi", "anular P45", "cincuenta mil de Pedro", "Pedro quedó debiendo",
])
def test_lo_que_parece_un_reporte_pasa(texto):
    assert parece_reporte_o_consulta(texto, CONCEPTOS)


# --- por el webhook ------------------------------------------------------------------------------------
def _payload(texto, wamid):
    return {"entry": [{"changes": [{"value": {"messages": [{
        "id": wamid, "from": TEL, "type": "text", "timestamp": "1788048000", "text": {"body": texto}}]}}]}]}


@pytest.fixture
def cliente_http(monkeypatch):
    monkeypatch.delenv("WHATSAPP_ALLOWED_NUMBERS", raising=False)
    monkeypatch.delenv("WHATSAPP_EQUIPO", raising=False)
    monkeypatch.delenv("FILTRAR_CHARLA", raising=False)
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


def test_la_charla_no_llega_al_modelo_ni_el_bot_contesta(cliente_http, monkeypatch):
    llamadas = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: llamadas.append(contenido))
    r = cliente_http.post("/webhook", json=_payload("Se apuntó a final de año", "c1")).json()
    assert llamadas == [] and r["status"] == "ignorado" and r["respuesta"] is None


def test_un_reporte_si_llega_al_modelo(cliente_http, monkeypatch):
    llamadas = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: llamadas.append(contenido) or {
                            "tipo": "ignorado", "contenido": "x", "uso": {}})
    cliente_http.post("/webhook", json=_payload("Beatriz Galeano pagó 50.000", "c2"))
    assert llamadas == ["Beatriz Galeano pagó 50.000"]


def test_el_filtro_se_puede_apagar(cliente_http, monkeypatch):
    monkeypatch.setenv("FILTRAR_CHARLA", "false")
    llamadas = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: llamadas.append(contenido) or {
                            "tipo": "ignorado", "contenido": "x", "uso": {}})
    cliente_http.post("/webhook", json=_payload("Se apuntó a final de año", "c3"))
    assert llamadas == ["Se apuntó a final de año"]


def test_un_nombre_suelto_de_cliente_no_es_charla(cliente_http, monkeypatch):
    monkeypatch.setattr(webhook.gym, "buscar_cliente", lambda db, nombre, umbral=80: [object()])
    llamadas = []
    monkeypatch.setattr(webhook, "procesar_mensaje_con_agente",
                        lambda db, contenido, reportado_por: llamadas.append(contenido) or {
                            "tipo": "ignorado", "contenido": "x", "uso": {}})
    cliente_http.post("/webhook", json=_payload("Sharith Sáenz", "c4"))
    assert llamadas == ["Sharith Sáenz"]


@pytest.mark.parametrize("texto", ["descartar", "descartada", "descartado", "resuelta", "cerrar"])
def test_las_palabras_para_descartar_una_duda(texto):
    from app.services.aclaraciones import es_cierre_manual
    assert es_cierre_manual(texto)


# --- nombre y apellido completos dentro del nombre de UN cliente: no se pregunta -----------------------
def test_nombre_y_apellido_contenidos_no_se_preguntan(monkeypatch):
    from app.services import agente
    monkeypatch.setattr(agente.gym, "nombre_cliente", lambda db, cid: "Mariana Villafrades Mendez")
    assert agente.pregunta_nombre_parcial(None, [("Mariana Méndez", [7])], {"cliente_id": 7}) is None


def test_una_sola_palabra_si_se_pregunta(monkeypatch):
    from app.services import agente
    monkeypatch.setattr(agente.gym, "nombre_cliente", lambda db, cid: "Mariana Villafrades Mendez")
    assert agente.pregunta_nombre_parcial(None, [("Mariana", [7])], {"cliente_id": 7})


def test_un_error_de_tipeo_si_se_pregunta(monkeypatch):
    from app.services import agente
    monkeypatch.setattr(agente.gym, "nombre_cliente", lambda db, cid: "Mariana Villafrades Mendez")
    assert agente.pregunta_nombre_parcial(None, [("Mariano Mendes", [7])], {"cliente_id": 7})


def test_si_tras_contestar_falta_otra_cosa_el_bot_la_dice(db, monkeypatch):
    from app.services import agente
    a = guardar_dudas(db, TEL, [{"pregunta": "Escribieron «Mariana Méndez»… ¿Es esa persona?", "texto_afectado": None}],
                      "Nana", mensaje_por_defecto="Rutina de Mariana Méndez", mensaje_completo=True)[0]
    monkeypatch.setattr(agente, "procesar_respuesta_aclaracion",
                        lambda db, aclaracion, texto, reportado_por: {
                            "tipo": "ambigua", "contenido": "¿Cuánto pagó por la rutina?", "uso": {}})
    r = agente.resolver_duda(db, a.id, "Si", TEL, "Nana", implicita=True, reescribir_pregunta=False)
    assert "sigue pendiente: Escribieron «Mariana Méndez»" in r["mensaje_bot"]
    assert "Todavía me falta: ¿Cuánto pagó por la rutina?" in r["mensaje_bot"]
    assert f"D{a.id} descartar" in r["mensaje_bot"]
    db.refresh(a)
    assert a.pregunta_generada.startswith("Escribieron")        # la duda guardada no se ensucia


# --- nombre casi igual al de la base y UN solo candidato: se asume (el «¿Confirmas?» muestra el nombre de la base) ---
@pytest.mark.parametrize("escrito, en_base", [
    ("Nelson Enrique Grajales Mejia", "Nelson Grajales"),      # nombre completo del banco; la base lo tiene corto
    ("Yolima ureña", "Yolima Urueña"),                          # una letra de menos
    ("Maria Gonzales", "Maria González"),                       # z / s
    ("Laura Julianna Trujillo", "Laura Juliana Trujillo"),     # una letra de más
])
def test_nombres_casi_iguales_con_un_solo_candidato_no_se_preguntan(monkeypatch, escrito, en_base):
    from app.services import agente
    monkeypatch.setattr(agente.gym, "nombre_cliente", lambda db, cid: en_base)
    assert agente.pregunta_nombre_parcial(None, [(escrito, [9])], {"cliente_id": 9}) is None


@pytest.mark.parametrize("escrito, en_base, ids", [
    ("Mario Lopez", "Maria Lopez", [9]),                       # el género cambia de persona
    ("Juan Perez", "Juana Perez", [9]),
    ("Yolima ureña", "Yolima Urueña", [9, 10]),                # dos candidatos: se pregunta
    ("Nelson Enrique Grajales Mejia", "Nelson Grajales", [9, 10]),
    ("Julian", "Julian Garcia", [9]),                          # una sola palabra
    ("Ana Gomez", "Ana Rojas", [9]),                           # otro apellido
    ("Camilo Pruba", "Camilo Prueba Nuevo", [9]),              # distinto número de palabras y letras
])
def test_nombres_distintos_o_con_varios_candidatos_si_se_preguntan(monkeypatch, escrito, en_base, ids):
    from app.services import agente
    monkeypatch.setattr(agente.gym, "nombre_cliente", lambda db, cid: en_base)
    assert agente.pregunta_nombre_parcial(None, [(escrito, ids)], {"cliente_id": 9})
