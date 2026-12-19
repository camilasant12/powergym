"""Pagar deudas sueltas y avisar cuando alguien que ya debe vuelve a quedar debiendo."""
import json
from decimal import Decimal

import httpx
import pytest

from app.services import agente_tools, gym, supabase_rest as sb
from app.services.agente_tools import (
    TOOLS, TOOLS_ESCRITURA, describir_accion, ejecutar_tool, validar_pago_deuda,
)


def test_pagar_deuda_es_una_herramienta_de_escritura():
    assert "pagar_deuda" in TOOLS_ESCRITURA
    assert any(t["name"] == "pagar_deuda" for t in TOOLS)


@pytest.fixture
def debe(monkeypatch):
    estado = {"total": Decimal("6900")}
    monkeypatch.setattr(agente_tools, "total_deuda", lambda db, cid: estado["total"] if cid else Decimal("0"))
    monkeypatch.setattr(agente_tools, "nombre_cliente", lambda db, cid: "Galindo")
    return estado


def test_una_deuda_nueva_de_alguien_que_ya_debe_avisa_que_se_suma(debe):
    t = describir_accion("registrar_deuda", {"cliente_id": 7, "monto": 6900}, db=object())
    assert "ya debe $6.900" in t and "se SUMA" in t and "$13.800" in t and "responde no" in t


def test_una_deuda_de_alguien_que_no_debe_nada_no_avisa(debe):
    debe["total"] = Decimal("0")
    assert "SUMA" not in describir_accion("registrar_deuda", {"cliente_id": 7, "monto": 6900}, db=object())


def test_un_cliente_nuevo_no_consulta_deudas(debe):
    t = describir_accion("registrar_deuda", {"cliente_id": None, "cliente_nombre": "Nuevo X", "monto": 500}, db=object())
    assert "SUMA" not in t


def test_describe_el_pago_que_salda_y_el_que_deja_resto(debe):
    saldada = describir_accion("pagar_deuda", {"cliente_id": 7, "monto": 6900, "metodo_pago": "EFECTIVO"}, db=object())
    assert "pago de $6.900" in saldada and "queda saldada" in saldada
    parcial = describir_accion("pagar_deuda", {"cliente_id": 7, "monto": 2000, "metodo_pago": "NEQUI"}, db=object())
    assert "debe $6.900" in parcial and "quedaría debiendo $4.900" in parcial and "NEQUI" in parcial


def test_validar_pago_de_deuda(debe):
    assert validar_pago_deuda(object(), "pagar_deuda", {"cliente_id": 7, "monto": 6900}) is None
    assert validar_pago_deuda(object(), "pagar_deuda", {"cliente_id": 7, "monto": 100}) is None
    mas = validar_pago_deuda(object(), "pagar_deuda", {"cliente_id": 7, "monto": 9000})
    assert "debe $6.900" in mas and "más de lo que debe" in mas
    debe["total"] = Decimal("0")
    sin = validar_pago_deuda(object(), "pagar_deuda", {"cliente_id": 7, "monto": 500})
    assert "no tiene deudas" in sin
    assert validar_pago_deuda(object(), "registrar_pago", {}) is None


def test_ejecutar_pagar_deuda_usa_efectivo_por_defecto_y_decimal(monkeypatch):
    llamado = {}

    def falso(db, cliente_id, monto, metodo_pago, reportado_por, mensaje_original):
        llamado.update(cliente_id=cliente_id, monto=monto, metodo=metodo_pago, por=reportado_por, msg=mensaje_original)
        return type("P", (), {"id": 12, "saldo_restante": Decimal("0")})()

    monkeypatch.setattr(agente_tools, "pagar_deuda", falso)
    r = ejecutar_tool(None, "pagar_deuda", {"cliente_id": 7, "monto": 6900.0, "reportado_por": "Betty"}, "Galindo pagó 6900")
    assert llamado == {"cliente_id": 7, "monto": Decimal("6900.0"), "metodo": "EFECTIVO", "por": "Betty", "msg": "Galindo pagó 6900"}
    assert r == {"pago_id": 12, "saldo_restante": "0"}


def test_buscar_cliente_muestra_cuanto_debe(monkeypatch):
    class C:
        def __init__(self, id, nombre):
            self.id, self.nombre = id, nombre

    monkeypatch.setattr(agente_tools, "buscar_cliente", lambda db, nombre_buscado: [C(7, "Galindo"), C(8, "Otro")])
    monkeypatch.setattr(agente_tools, "total_deuda", lambda db, cid: Decimal("6900") if cid == 7 else Decimal("0"))
    r = ejecutar_tool(None, "buscar_cliente", {"nombre": "Galindo"}, "x")
    assert r["clientes"] == [{"id": 7, "nombre": "Galindo", "debe": "6900"}, {"id": 8, "nombre": "Otro"}]


# ---------- contra Supabase (simulado)
@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("GYM_BACKEND", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "http://supabase.test")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "clave-secreta")
    gym.limpiar_cache()
    llamadas, respuestas = [], {}

    def handler(req: httpx.Request) -> httpx.Response:
        nombre = req.url.path.rsplit("/", 1)[-1]
        llamadas.append((nombre, json.loads(req.content or b"{}")))
        r = respuestas.get(nombre)
        if isinstance(r, Exception):
            return httpx.Response(400, json={"code": "P0001", "message": str(r)})
        return httpx.Response(200, text=json.dumps(r))

    sb.usar_transporte(httpx.MockTransport(handler))
    yield llamadas, respuestas
    sb.usar_transporte(None)
    gym.limpiar_cache()


def test_deudas_pendientes_y_total_con_supabase(api):
    llamadas, respuestas = api
    respuestas["bot_client_debts"] = [
        {"number": 1, "concepto": "Deuda general", "monto": 6900, "pagado": 0, "saldo": 6900},
        {"number": 2, "concepto": "agua", "monto": 5000, "pagado": 2000, "saldo": 3000},
    ]
    assert [d["saldo"] for d in gym.deudas_pendientes(None, 7)] == [Decimal("6900"), Decimal("3000")]
    assert gym.total_deuda(None, 7) == Decimal("9900")
    assert llamadas[0] == ("bot_client_debts", {"p_client_number": 7})
    assert gym.deudas_pendientes(None, None) == []


def test_pagar_deuda_llama_a_la_funcion_de_la_base(api):
    llamadas, respuestas = api
    respuestas["bot_pay_debt"] = {"number": 31, "saldo_restante": 3000}
    r = gym.pagar_deuda(None, 7, Decimal("6900"), "EFECTIVO", "Betty", "Galindo pagó 6900")
    assert (r.id, r.saldo_restante) == (31, Decimal("3000"))
    nombre, cuerpo = llamadas[0]
    assert nombre == "bot_pay_debt"
    assert {k: v for k, v in cuerpo.items() if k != "p_amount"} == {
        "p_client_number": 7, "p_method": "EFECTIVO", "p_reported_by": "Betty", "p_original_message": "Galindo pagó 6900"}
    assert float(llamadas[0][1]["p_amount"]) == 6900.0


def test_con_la_base_local_pagar_deuda_avisa_que_no_esta_disponible(monkeypatch):
    monkeypatch.setenv("GYM_BACKEND", "local")
    assert gym.deudas_pendientes(None, 7) == []
    with pytest.raises(ValueError, match="supabase"):
        gym.pagar_deuda(None, 7, Decimal("100"), "EFECTIVO", "Betty", "x")


# ---------- anular el pago de una deuda / de una membresía con renovaciones encadenadas
def _anular(api, monkeypatch, resultado_base):
    from app.services.anulaciones import manejar_anulacion
    llamadas, respuestas = api
    monkeypatch.setenv("WHATSAPP_ADMINS", "573001")
    monkeypatch.setenv("WHATSAPP_EQUIPO", "573001:Betty")
    respuestas["bot_entry_info"] = {"reported_by": "Betty", "amount": 6900, "client_name": "Galindo", "voided": False}
    respuestas["bot_void"] = {"client_name": "Galindo", **resultado_base}
    return manejar_anulacion(None, 85, "573001")["mensaje_bot"]


def test_anular_pago_de_deuda_dice_que_la_deuda_se_reabrio(api, monkeypatch):
    t = _anular(api, monkeypatch, {"debt_reopened": 6900})
    assert "Anulé P85" in t and "La deuda se reabrió" in t and "$6.900" in t


def test_anular_un_pago_normal_no_menciona_deuda_ni_fechas(api, monkeypatch):
    t = _anular(api, monkeypatch, {"subscription_canceled": True, "dates_recalculated": 0})
    assert "deuda" not in t and "Corrí" not in t and "Cancelé la membresía" in t


def test_anular_con_membresias_encadenadas_dice_que_se_corrieron_las_fechas(api, monkeypatch):
    t = _anular(api, monkeypatch, {"subscription_canceled": True, "dates_recalculated": 2, "later_subscriptions": False})
    assert "Corrí las fechas de 2 membresías posteriores" in t and "no se recalcularon" not in t


def test_anular_con_una_membresia_posterior_en_singular(api, monkeypatch):
    t = _anular(api, monkeypatch, {"subscription_canceled": True, "dates_recalculated": 1})
    assert "Corrí las fechas de 1 membresía posterior." in t


def test_si_quedan_membresias_sin_poder_correrse_sigue_el_aviso(api, monkeypatch):
    t = _anular(api, monkeypatch, {"subscription_canceled": True, "dates_recalculated": 0, "later_subscriptions": True})
    assert "no se recalcularon" in t


def test_saldo_de_membresia_cuenta_como_deuda_para_pagar(api, monkeypatch):
    monkeypatch.setattr(agente_tools, "nombre_cliente", lambda db, cid: "Fulanita")
    llamadas, respuestas = api
    respuestas["bot_client_debts"] = [{"concepto": "Saldo de Mensualidad", "monto": 10000, "pagado": 0, "saldo": 10000}]
    assert gym.total_deuda(None, 9) == Decimal("10000")
    assert validar_pago_deuda(None, "pagar_deuda", {"cliente_id": 9, "monto": 10000}) is None
    assert "más de lo que debe" in validar_pago_deuda(None, "pagar_deuda", {"cliente_id": 9, "monto": 20000})


def test_mensaje_tras_pagar_deuda_dice_cuanto_queda_debiendo(monkeypatch):
    from app.services import confirmaciones as c
    monkeypatch.setattr("app.services.gym.nombre_cliente", lambda db, cid: "Galindo")
    assert c._mensaje_pago_deuda(None, {"cliente_id": 7}, {"saldo_restante": "13800"}) == \
        "✅ Registrado. Galindo queda debiendo $13.800."
    assert "ya no debe nada" in c._mensaje_pago_deuda(None, {"cliente_id": 7}, {"saldo_restante": "0"})


def test_pago_de_membresia_por_menos_del_precio_pregunta_si_es_abono(monkeypatch):
    monkeypatch.setattr(agente_tools, "precios_catalogo", lambda db: ({1: Decimal("50000")}, {}))
    monkeypatch.setattr(agente_tools, "nombre_membresia", lambda db, i: "Mensualidad")
    args = {"lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": 1, "monto": 35000}]}
    t = agente_tools.pregunta_monto_no_cuadra(None, "registrar_pago", args, "x")
    assert "abono" in t and "$35.000" in t and "$50.000" in t and "$15.000" in t
    # un monto mayor al precio, o un producto, sigue con la pregunta general
    args["lineas"][0]["monto"] = 70000
    assert "¿Qué pagó exactamente?" in agente_tools.pregunta_monto_no_cuadra(None, "registrar_pago", args, "x")


def test_nombre_que_no_coincide_exacto_pregunta_si_es_ese_cliente(monkeypatch):
    from app.services import agente
    monkeypatch.setattr(agente.gym, "nombre_cliente", lambda db, cid: "Laura Juliana Trujillo")
    q = agente.pregunta_nombre_parcial(None, [("Juliana", [5])], {"cliente_id": 5})
    assert "Juliana" in q and "Laura Juliana Trujillo" in q
    # un error de tipeo de más de una letra tampoco se asume (una sola letra sí: ver test_nombres_casi_iguales)
    assert agente.pregunta_nombre_parcial(None, [("Laura Julianaa Trujilo", [5])], {"cliente_id": 5})
    # exacto (mayúsculas y tildes no cuentan), o si alguna búsqueda fue exacta: no pregunta
    assert agente.pregunta_nombre_parcial(None, [("laura juliana trujillo", [5])], {"cliente_id": 5}) is None
    assert agente.pregunta_nombre_parcial(None, [("Juliana", [5]), ("Laura Juliana Trujillo", [5])], {"cliente_id": 5}) is None
    # cliente nuevo: no aplica
    assert agente.pregunta_nombre_parcial(None, [("Juliana", [5])], {"cliente_id": None}) is None


def test_pago_de_membresia_por_menos_del_precio_se_propone_como_abono(monkeypatch):
    monkeypatch.setattr(agente_tools, "precios_catalogo", lambda db: ({1: Decimal("50000")}, {}))
    entrada = {"cliente_id": 5, "metodo_pago": "EFECTIVO", "monto_total": 35000,
               "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": 1, "monto": 35000}]}
    tool, args = agente_tools.como_abono(None, "registrar_pago", entrada)
    assert tool == "registrar_pago_parcial"
    assert args == {"cliente_id": 5, "metodo_pago": "EFECTIVO", "monto_pagado": 35000, "monto_esperado": 50000,
                    "tipo_membresia_id": 1}
    assert agente_tools.validar_montos_contra_catalogo(None, tool, args) is None
    # precio exacto, de más, varias líneas o producto: no es abono
    for monto in (50000, 70000):
        e = {**entrada, "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": 1, "monto": monto}]}
        assert agente_tools.como_abono(None, "registrar_pago", e) is None
    assert agente_tools.como_abono(None, "registrar_deuda", entrada) is None


def test_la_respuesta_a_otra_duda_no_confirma_el_nombre():
    from app.services.agente import _nombre_ya_confirmado
    otra = 'Mensaje original: "uliana pago 35 mil"\nPregunta que se hizo: "¿Es completa o abono?"\nRespuesta recibida: "Abono"'
    nombre = 'Mensaje original: "uliana pago 35 mil"\nPregunta que se hizo: "Escribieron «uliana» y encontré a X. ¿Es esa persona?"\nRespuesta recibida: "sí"'
    assert not _nombre_ya_confirmado(otra)
    assert _nombre_ya_confirmado(nombre)
    assert not _nombre_ya_confirmado("Juliana pagó 35 mil")


@pytest.mark.parametrize("texto,esperado", [
    ("Juliana pago 35 mil de mensualidad", [35000]), ("pagó $35.000", [35000]), ("pagó 35000 efectivo", [35000]),
    ("pagó 35k", [35000]), ("Perenceno pagó 35 de mensualidad", [35000]), ("pagó el 28 de octubre", []),
    ("3 rutinas y 2 aguas", []), ("pagó 100 mil y 50 mil", [100000, 50000]),
])
def test_montos_en_texto(texto, esperado):
    assert agente_tools.montos_en_texto(texto) == esperado


def test_restaurar_monto_cuando_el_modelo_pierde_la_cifra():
    args = {"cliente_nombre": "Juliana Calderon", "metodo_pago": "EFECTIVO", "monto_total": 50000,
            "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": 1}]}
    texto = ('Mensaje original: "Juliana pago 35 mil de mensualidad"\n'
             'Pregunta que se hizo: "¿Es la mensualidad completa o un abono de los 50 mil?"\n'
             'Respuesta recibida: "Cliente nuevo, Juliana Calderon"')
    r = agente_tools.restaurar_monto("registrar_pago", args, texto)
    assert r["lineas"][0]["monto"] == 35000 and "monto_total" not in r
    # si el modelo sí mandó el monto, o el mensaje trae varios, no se toca
    con_monto = {**args, "lineas": [{**args["lineas"][0], "monto": 50000}]}
    assert agente_tools.restaurar_monto("registrar_pago", con_monto, texto) == con_monto
    assert agente_tools.restaurar_monto("registrar_pago", args, "pagó 100 mil y 50 mil") == args
