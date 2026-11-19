"""El bot contra Supabase, con la conexión simulada: se comprueba qué llama y cómo traduce las respuestas."""
import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.models.models import EstadoPago, MetodoPago, TipoPago
from app.services import gym, supabase_rest as sb

CLIENTES = [
    {"number": 1, "name": "Camilo Prueba", "alias": None, "phone": None},
    {"number": 2, "name": "Laura Mejía", "alias": "la de las 6", "phone": None},
]
CATALOGO = {
    "plans": [{"number": 1, "name": "MENSUALIDAD", "duration_unit": "month", "duration_count": 1, "price": 50000},
              {"number": 2, "name": "QUINCENA", "duration_unit": "day", "duration_count": 15, "price": 30000}],
    "products": [{"number": 1, "name": "agua", "kind": "product", "price": 2000}],
}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("GYM_BACKEND", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "http://supabase.test")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "clave-secreta")
    gym.limpiar_cache()
    llamadas, respuestas = [], {}

    def handler(req: httpx.Request) -> httpx.Response:
        nombre = req.url.path.rsplit("/", 1)[-1]
        cuerpo = json.loads(req.content or b"{}")
        llamadas.append((nombre, cuerpo, dict(req.headers)))
        r = respuestas.get(nombre)
        if isinstance(r, Exception):
            return httpx.Response(400, json={"code": "P0001", "message": str(r)})
        return httpx.Response(200, text=json.dumps(r))

    respuestas.update(bot_clients=CLIENTES, bot_catalog=CATALOGO)
    sb.usar_transporte(httpx.MockTransport(handler))
    yield llamadas, respuestas
    sb.usar_transporte(None)
    gym.limpiar_cache()


def test_busca_clientes_por_nombre_y_por_alias(api):
    assert [c.id for c in gym.buscar_cliente(None, "camilo prueba")] == [1]
    assert [c.id for c in gym.buscar_cliente(None, "la de las 6")] == [2]
    assert gym.buscar_cliente(None, "Zacarías Inexistente") == []


def test_llama_con_la_clave_secreta(api):
    llamadas, _ = api
    gym.buscar_cliente(None, "camilo")
    _, _, headers = llamadas[0]
    assert headers["apikey"] == "clave-secreta" and headers["authorization"] == "Bearer clave-secreta"


def test_catalogo_traduce_dias_y_tipos(api):
    cat = gym.catalogo(None)
    assert [(m["id"], m["nombre"], m["dias"]) for m in cat["membresias"]] == [(1, "MENSUALIDAD", 30), (2, "QUINCENA", 15)]
    assert cat["productos"][0]["tipo"] == "PRODUCTO"


def test_registrar_pago_mixto_manda_una_llamada_con_las_dos_lineas(api):
    llamadas, resp = api
    resp["bot_register_payment"] = {"client_number": 1, "entries": [{"kind": "payment", "number": 45}, {"kind": "product_sale", "number": 46}]}
    pago = gym.registrar_pago(
        None, 1, Decimal("52000"), MetodoPago.NEQUI,
        [{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": 1},
         {"tipo": TipoPago.PRODUCTO, "monto": Decimal("2000"), "producto_servicio_id": 1}],
        "Guillén", "Camilo pagó mensualidad y agua")
    assert pago.id == 45 and pago.estado == EstadoPago.CONFIRMADO
    _, cuerpo, _ = llamadas[-1]
    assert cuerpo["p_method"] == "NEQUI"          # SQL lo traduce a transferencia
    assert cuerpo["p_lines"] == [{"kind": "membership", "amount": "50000", "plan_number": 1},
                                 {"kind": "product", "amount": "2000", "product_number": 1}]


def test_lineas_que_no_suman_no_se_registran(api):
    llamadas, _ = api
    with pytest.raises(ValueError):
        gym.registrar_pago(None, 1, Decimal("60000"), MetodoPago.EFECTIVO,
                           [{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": 1}], "Betty", "x")
    assert not any(n == "bot_register_payment" for n, _, _ in llamadas)


def test_error_de_negocio_llega_como_valueerror_en_espanol(api):
    _, resp = api
    resp["bot_register_payment"] = Exception("El monto supera el saldo pendiente")
    with pytest.raises(ValueError, match="supera el saldo"):
        gym.registrar_pago(None, 1, Decimal("50000"), MetodoPago.EFECTIVO,
                           [{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": 1}], "Betty", "x")


def test_cliente_nuevo_se_crea_antes_de_pagar(api):
    llamadas, resp = api
    resp["bot_create_client"] = {"number": 3, "name": "Pedro Nuevo"}
    resp["bot_register_payment"] = {"client_number": 3, "entries": [{"kind": "payment", "number": 50}]}
    gym.registrar_pago(None, None, Decimal("50000"), MetodoPago.EFECTIVO,
                       [{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": 1}],
                       "Betty", "Pedro Nuevo pagó", cliente_nombre="Pedro Nuevo")
    nombres = [n for n, _, _ in llamadas]
    assert nombres.index("bot_create_client") < nombres.index("bot_register_payment")
    assert llamadas[-1][1]["p_client_number"] == 3


def test_pago_parcial_de_membresia_manda_el_esperado(api):
    llamadas, resp = api
    resp["bot_register_payment"] = {"client_number": 1, "entries": [{"kind": "payment", "number": 47}]}
    r = gym.registrar_pago_parcial(None, 1, Decimal("30000"), Decimal("50000"), MetodoPago.EFECTIVO,
                                   "Guillén", "abonó", tipo_membresia_id=1)
    assert r["pago"].id == 47
    assert llamadas[-1][1]["p_lines"][0]["expected"] == "50000"


def test_estado_de_membresia_convierte_fechas(api):
    _, resp = api
    resp["bot_membership_state"] = {"estado": "ACTIVA", "tipo_membresia": "MENSUALIDAD",
                                    "fecha_inicio": "2026-10-01", "fecha_fin": "2026-10-30", "dias_restantes": 2}
    r = gym.get_membresia_estado(None, 1)
    assert r["fecha_fin"] == date(2026, 10, 30) and r["dias_restantes"] == 2


def test_saldo_y_cierre_usan_decimal(api):
    _, resp = api
    resp["bot_client_balance"] = 20000.5
    resp["bot_daily_close"] = {"fecha": "2026-10-29", "total_general": 340000, "por_metodo_pago": {"EFECTIVO": 190000},
                               "por_categoria": {}, "cantidad_pagos": 5, "pendientes_de_aclaracion": 0}
    assert gym.get_customer_balance(None, 1) == Decimal("20000.5")
    c = gym.get_cierre_diario(None, date(2026, 10, 29))
    assert c["fecha"] == date(2026, 10, 29) and c["total_general"] == 340000


def test_anular_otro_pago_ajeno_lo_rechaza(api, monkeypatch):
    from app.services import anulaciones
    _, resp = api
    resp["bot_entry_info"] = {"kind": "payment", "number": 45, "reported_by": "Guillén", "amount": 50000,
                              "client_name": "Camilo Prueba", "voided": False}
    monkeypatch.setattr(anulaciones, "nombre_del_equipo", lambda t: "Nana")
    monkeypatch.setattr(anulaciones, "es_admin", lambda t: False)
    r = anulaciones.manejar_anulacion(None, 45, "573000000000")
    assert r["status"] == "anulacion_rechazada" and "Guillén" in r["mensaje_bot"]


def test_anular_propio_pago_llama_bot_void(api, monkeypatch):
    from app.services import anulaciones
    llamadas, resp = api
    resp["bot_entry_info"] = {"kind": "payment", "number": 45, "reported_by": "Betty", "amount": 50000,
                              "client_name": "Camilo Prueba", "voided": False}
    resp["bot_void"] = {"client_name": "Camilo Prueba", "subscription_canceled": True, "later_subscriptions": []}
    monkeypatch.setattr(anulaciones, "nombre_del_equipo", lambda t: "Betty")
    monkeypatch.setattr(anulaciones, "es_admin", lambda t: False)
    r = anulaciones.manejar_anulacion(None, 45, "573000000000")
    assert r["status"] == "pago_anulado" and "Cancelé la membresía" in r["mensaje_bot"]
    assert llamadas[-1][0] == "bot_void" and llamadas[-1][1]["p_voided_by"] == "Betty"


def test_detalle_de_pago_en_supabase(api):
    from app.services.detalle_pago import describir_pago
    _, resp = api
    resp["bot_payment_detail"] = {"number": 85, "cliente": "Camilo Prueba", "concepto": "SEMANA", "monto": 18000,
                                  "metodo": "EFECTIVO", "fecha": "2026-10-29 09:41", "reportado_por": "Guillén",
                                  "anulado": True, "anulado_por": "Betty", "motivo": "duplicado"}
    texto = describir_pago(None, 85)
    assert texto.startswith("P85 · Camilo Prueba · Semana $18.000 · Efectivo · 29/10 09:41")
    assert "ANULADO por Betty (duplicado)" in texto
    resp["bot_payment_detail"] = None
    assert describir_pago(None, 999) == "No encuentro el pago P999."


def test_pago_con_fecha_inicio_y_telefono_para_cliente_nuevo(api):
    llamadas, resp = api
    resp["bot_create_client"] = {"number": 9, "name": "Natalia Osorio"}
    resp["bot_register_payment"] = {"client_number": 9, "entries": [{"kind": "payment", "number": 60}]}
    gym.registrar_pago(None, None, Decimal("50000"), MetodoPago.EFECTIVO,
                       [{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": 1}],
                       "Betty", "Natalia Osorio mensualidad", cliente_nombre="Natalia Osorio",
                       telefono="311 591 7894", fecha_inicio=date(2026, 10, 14))
    crear = next(c for c in llamadas if c[0] == "bot_create_client")
    assert crear[1]["p_phone"] == "3115917894"
    pago = next(c for c in llamadas if c[0] == "bot_register_payment")
    assert pago[1]["p_lines"][0]["start_date"] == "2026-10-14"
    assert pago[1]["p_client_number"] == 9


def test_cliente_nuevo_lleva_quien_lo_reporto_y_el_mensaje(api):
    # trazabilidad: el evento "cliente creado" del panel muestra quién lo pidió y con qué mensaje
    llamadas, resp = api
    resp["bot_create_client"] = {"number": 4, "name": "Pedro Nuevo"}
    resp["bot_register_payment"] = {"client_number": 4, "entries": [{"kind": "payment", "number": 51}]}
    gym.registrar_pago(None, None, Decimal("50000"), MetodoPago.EFECTIVO,
                       [{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": 1}],
                       "Betty", "Pedro Nuevo pagó 50 mil", cliente_nombre="Pedro Nuevo")
    crear = next(c for c in llamadas if c[0] == "bot_create_client")
    assert crear[1]["p_reported_by"] == "Betty"
    assert crear[1]["p_original_message"] == "Pedro Nuevo pagó 50 mil"
