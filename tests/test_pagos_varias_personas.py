"""Varias personas pagando lo mismo: el programa reparte (cada una su precio) y comprueba el total dicho."""
from decimal import Decimal

import pytest

from app.models.models import ProductoServicio, TipoMembresia, TipoMembresiaEnum, TipoProductoServicio
from app.services.agente_tools import completar_montos, repartir_pagos_de_varias_personas, validar_montos_contra_catalogo


@pytest.fixture
def cat(db):
    m = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    q = TipoMembresia(nombre=TipoMembresiaEnum.QUINCENA, dias=15, precio_referencia=Decimal("28000"))
    agua = ProductoServicio(nombre="agua", precio_referencia=Decimal("500"), tipo=TipoProductoServicio.PRODUCTO)
    db.add_all([m, q, agua])
    db.commit()
    return m, q, agua


def _pago(nombre, plan):
    return {"cliente_nombre": nombre, "metodo_pago": "EFECTIVO",
            "lineas": [{"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": plan.id}]}


def test_ana_y_luis_pagaron_mensualidad_cada_uno_paga_su_precio(db, cat):
    m, _, _ = cat
    pagos = [_pago("Ana Gómez", m), _pago("Luis Pérez", m)]
    r = repartir_pagos_de_varias_personas(db, pagos, "Ana Gómez y Luis Pérez pagaron mensualidad")
    assert r == {"aplica": True, "pregunta": None}
    for p in pagos:
        c = completar_montos(db, "registrar_pago", p)
        assert c["monto_total"] == 50000 and validar_montos_contra_catalogo(db, "registrar_pago", c) is None


def test_un_total_que_es_n_veces_el_precio_se_asume_sin_preguntar(db, cat):
    m, _, _ = cat
    pagos = [_pago("Ana Gómez", m), _pago("Luis Pérez", m)]
    assert repartir_pagos_de_varias_personas(db, pagos, "Ana Gómez y Luis Pérez pagaron 100 mil") == \
        {"aplica": True, "pregunta": None}


def test_un_total_que_no_cuadra_pregunta_como_se_reparte(db, cat):
    m, _, _ = cat
    pagos = [_pago("Ana Gómez", m), _pago("Luis Pérez", m)]
    r = repartir_pagos_de_varias_personas(db, pagos, "Ana Gómez y Luis Pérez pagaron 70 mil")
    assert r["aplica"] and "$70.000" in r["pregunta"] and "$100.000" in r["pregunta"] and "2 personas" in r["pregunta"]


def test_planes_distintos_suman_sus_precios(db, cat):
    m, q, _ = cat
    pagos = [_pago("Ana Gómez", m), _pago("Luis Pérez", q)]
    assert repartir_pagos_de_varias_personas(db, pagos, "Ana mensualidad y Luis quincena, 78 mil")["pregunta"] is None
    assert repartir_pagos_de_varias_personas(db, pagos, "Ana mensualidad y Luis quincena, 80 mil")["pregunta"]


def test_cada_uno_con_su_monto_no_se_toca(db, cat):
    m, _, _ = cat
    pagos = [_pago("Ana Gómez", m), _pago("Luis Pérez", m)]
    r = repartir_pagos_de_varias_personas(db, pagos, "Ana pagó 50 mil y Luis pagó 35 mil")
    assert r["aplica"] is False


def test_una_sola_persona_no_es_un_reparto(db, cat):
    m, _, _ = cat
    assert repartir_pagos_de_varias_personas(db, [_pago("Ana Gómez", m)], "Ana pagó 35 mil")["aplica"] is False


def test_la_misma_persona_dos_veces_no_es_un_reparto(db, cat):
    m, _, _ = cat
    pagos = [_pago("Ana Gómez", m), _pago("ana gómez", m)]
    assert repartir_pagos_de_varias_personas(db, pagos, "Ana pagó 100 mil")["aplica"] is False


def test_dos_mensualidades_de_una_persona_son_dos_lineas(db, cat):
    m, _, _ = cat
    c = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "lineas": [
        {"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": m.id, "cantidad": 2}]})
    assert [l["monto"] for l in c["lineas"]] == [50000, 50000] and c["monto_total"] == 100000
    assert validar_montos_contra_catalogo(db, "registrar_pago", c) is None


def test_dos_mensualidades_con_el_monto_dicho_exacto(db, cat):
    m, _, _ = cat
    c = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "monto_total": 100000, "lineas": [
        {"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": m.id, "cantidad": 2, "monto": 100000}]})
    assert [l["monto"] for l in c["lineas"]] == [50000, 50000] and c["monto_total"] == 100000


def test_mensualidad_mas_agua_con_un_monto_que_no_cuadra_sigue_siendo_ambiguo(db, cat):
    m, _, agua = cat
    # 53 mil = 50.000 + 3.000: con agua a 500 serían 6 aguas; el mensaje no lo desglosa y el programa no lo adivina
    c = completar_montos(db, "registrar_pago", {"metodo_pago": "EFECTIVO", "monto_total": 53000, "lineas": [
        {"tipo": "MEMBERSHIP_PAYMENT", "tipo_membresia_id": m.id, "monto": 53000},
        {"tipo": "PRODUCT_SALE", "producto_servicio_id": agua.id, "monto": 0}]})
    assert validar_montos_contra_catalogo(db, "registrar_pago", c) is not None


def test_nombre_identico_a_un_unico_cliente_se_convierte_en_id(db, monkeypatch):
    from types import SimpleNamespace
    from app.services import agente_tools
    monkeypatch.setattr(agente_tools, "buscar_cliente",
                        lambda db, nombre_buscado: [SimpleNamespace(id=7, nombre="Deudor Prueba")])
    r = agente_tools.resolver_cliente_exacto(db, {"cliente_nombre": "deudor prueba", "monto": 6900})
    assert r == {"monto": 6900, "cliente_id": 7}


def test_nombre_parecido_no_se_convierte_en_id(db, monkeypatch):
    from types import SimpleNamespace
    from app.services import agente_tools
    monkeypatch.setattr(agente_tools, "buscar_cliente",
                        lambda db, nombre_buscado: [SimpleNamespace(id=7, nombre="Linda Briyith Sánchez Soto")])
    entrada = {"cliente_nombre": "Linda briyiht Sánchez soto"}
    assert agente_tools.resolver_cliente_exacto(db, entrada) == entrada


def test_dos_clientes_con_el_mismo_nombre_no_se_resuelve(db, monkeypatch):
    from types import SimpleNamespace
    from app.services import agente_tools
    monkeypatch.setattr(agente_tools, "buscar_cliente", lambda db, nombre_buscado: [
        SimpleNamespace(id=1, nombre="Ana Gómez"), SimpleNamespace(id=2, nombre="Ana Gómez")])
    entrada = {"cliente_nombre": "Ana Gómez"}
    assert agente_tools.resolver_cliente_exacto(db, entrada) == entrada


def test_cada_persona_con_el_mismo_monto_no_se_reparte(db, cat):
    """«Diego rutina 5000» y «Karen rutina 5000»: son dos montos iguales, uno por persona, no un total para repartir."""
    m, _, _ = cat
    pagos = [_pago("Diego Bocanegra", m), _pago("Karen García", m)]
    r = repartir_pagos_de_varias_personas(db, pagos, "Diego Bocanegra pagó 50000\nKaren García pagó 50000")
    assert r["aplica"] is False and r["pregunta"] is None


def test_un_solo_monto_para_dos_personas_sigue_preguntando(db, cat):
    m, _, _ = cat
    pagos = [_pago("Diego Bocanegra", m), _pago("Karen García", m)]
    r = repartir_pagos_de_varias_personas(db, pagos, "Diego y Karen pagaron mensualidad 70 mil")
    assert r["aplica"] is True and r["pregunta"]
