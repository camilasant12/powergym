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
    assert "ya debe $6900" in t and "se SUMA" in t and "$13800" in t and "responde no" in t


def test_una_deuda_de_alguien_que_no_debe_nada_no_avisa(debe):
    debe["total"] = Decimal("0")
    assert "SUMA" not in describir_accion("registrar_deuda", {"cliente_id": 7, "monto": 6900}, db=object())


def test_un_cliente_nuevo_no_consulta_deudas(debe):
    t = describir_accion("registrar_deuda", {"cliente_id": None, "cliente_nombre": "Nuevo X", "monto": 500}, db=object())
    assert "SUMA" not in t


def test_describe_el_pago_que_salda_y_el_que_deja_resto(debe):
    saldada = describir_accion("pagar_deuda", {"cliente_id": 7, "monto": 6900, "metodo_pago": "EFECTIVO"}, db=object())
    assert "pago de $6900" in saldada and "queda saldada" in saldada
    parcial = describir_accion("pagar_deuda", {"cliente_id": 7, "monto": 2000, "metodo_pago": "NEQUI"}, db=object())
    assert "debe $6900" in parcial and "quedaría debiendo $4900" in parcial and "NEQUI" in parcial


def test_validar_pago_de_deuda(debe):
    assert validar_pago_deuda(object(), "pagar_deuda", {"cliente_id": 7, "monto": 6900}) is None
    assert validar_pago_deuda(object(), "pagar_deuda", {"cliente_id": 7, "monto": 100}) is None
    mas = validar_pago_deuda(object(), "pagar_deuda", {"cliente_id": 7, "monto": 9000})
    assert "debe $6900" in mas and "más de lo que debe" in mas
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
