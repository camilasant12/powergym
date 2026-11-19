# tests/test_vencimientos_y_zona_horaria.py
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.models import (
    Cliente, EstadoPago, Membresia, MetodoPago, Pago, TipoMembresia, TipoMembresiaEnum,
)
from app.services.comandos import ComandoConocido, ejecutar_comando
from app.services.fechas import ZONA_HORARIA, hoy, limites_del_dia
from app.services.membresias import obtener_membresias_por_vencer
from app.services.pagos import get_pagos_cliente
from app.services.reportes import get_cierre_diario

HOY = hoy()


def _cliente_que_vence(db, nombre, fecha_fin, tipo):
    cliente = Cliente(nombre=nombre)
    db.add(cliente)
    db.flush()
    db.add(Membresia(cliente_id=cliente.id, tipo_membresia_id=tipo.id,
                     fecha_inicio=fecha_fin - timedelta(days=30), fecha_fin=fecha_fin))
    return cliente


@pytest.fixture
def mensualidad(db):
    tipo = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(tipo)
    db.commit()
    return tipo


@pytest.fixture
def clientes_por_vencer(db, mensualidad):
    """Un cliente que vence cada día, de ayer a dentro de 3 días (agregados desordenados)."""
    for nombre, dias in [("Vence +3", 3), ("Vence +1", 1), ("Venció ayer", -1), ("Vence hoy", 0), ("Vence +2", 2)]:
        _cliente_que_vence(db, nombre, HOY + timedelta(days=dias), mensualidad)
    db.commit()


# ---------------------------------------------------------------- por vencer

def test_por_defecto_hoy_y_los_dos_dias_siguientes_en_orden(db, clientes_por_vencer):
    resultado = obtener_membresias_por_vencer(db)
    assert [r["cliente_nombre"] for r in resultado] == ["Vence hoy", "Vence +1", "Vence +2"]
    assert [r["dias_restantes"] for r in resultado] == [0, 1, 2]


def test_las_ya_vencidas_no_salen(db, clientes_por_vencer):
    nombres = [r["cliente_nombre"] for r in obtener_membresias_por_vencer(db, days=30)]
    assert "Venció ayer" not in nombres


def test_dias_es_parametrico(db, clientes_por_vencer):
    assert [r["cliente_nombre"] for r in obtener_membresias_por_vencer(db, days=1)] == ["Vence hoy"]
    assert len(obtener_membresias_por_vencer(db, days=4)) == 4


def test_dias_menor_a_uno_es_error(db):
    with pytest.raises(ValueError):
        obtener_membresias_por_vencer(db, days=0)


def test_quien_ya_renovo_no_aparece(db, mensualidad):
    cliente = _cliente_que_vence(db, "Renovó", HOY, mensualidad)
    db.add(Membresia(cliente_id=cliente.id, tipo_membresia_id=mensualidad.id,
                     fecha_inicio=HOY + timedelta(days=1), fecha_fin=HOY + timedelta(days=31)))
    db.commit()
    assert obtener_membresias_por_vencer(db) == []


def test_identifica_por_id_aunque_haya_nombres_iguales(db, mensualidad):
    a = _cliente_que_vence(db, "Laura Gómez", HOY, mensualidad)
    b = _cliente_que_vence(db, "Laura Gómez", HOY + timedelta(days=1), mensualidad)
    db.commit()
    resultado = obtener_membresias_por_vencer(db)
    assert [r["cliente_id"] for r in resultado] == [a.id, b.id]


def test_comando_vencimientos_funciona_con_resultados(db, clientes_por_vencer):
    texto = ejecutar_comando(db, ComandoConocido.VENCIMIENTOS)
    lineas = texto.splitlines()
    assert lineas[0] == "⏳ Vencen en los próximos 3 días (3)"
    assert lineas[1] == "1. Vence hoy · hoy"
    assert lineas[2].startswith("2. Vence +1 · mañana (")
    assert lineas[3].startswith("3. Vence +2 · en 2 días (")


# ---------------------------------------------------------------- zona horaria

def test_limites_del_dia_son_hora_de_colombia():
    inicio, fin = limites_del_dia(date(2026, 8, 22))
    assert inicio.utcoffset() == timedelta(hours=-5)
    assert inicio.astimezone(timezone.utc) == datetime(2026, 8, 22, 5, tzinfo=timezone.utc)
    assert fin - inicio == timedelta(days=1)


def _pago_de_noche(db):
    """22 de agosto, 8 p.m. en Colombia = 23 de agosto, 1 a.m. en UTC."""
    cliente = Cliente(nombre="Pago Nocturno")
    db.add(cliente)
    db.flush()
    pago = Pago(cliente_id=cliente.id, monto_total=Decimal("50000"), metodo_pago=MetodoPago.EFECTIVO,
                reportado_por="Guillén", estado=EstadoPago.CONFIRMADO,
                timestamp=datetime(2026, 8, 23, 1, 0, tzinfo=timezone.utc))
    db.add(pago)
    db.commit()
    return cliente, pago


def test_cierre_cuenta_el_pago_de_la_noche_en_su_dia(db):
    _pago_de_noche(db)
    assert get_cierre_diario(db, fecha=date(2026, 8, 22))["cantidad_pagos"] == 1
    assert get_cierre_diario(db, fecha=date(2026, 8, 23))["cantidad_pagos"] == 0


def test_pagos_de_un_cliente_usan_el_dia_de_colombia(db):
    cliente, pago = _pago_de_noche(db)
    del_22 = get_pagos_cliente(db, cliente.id, fecha=date(2026, 8, 22))
    assert [p["pago_id"] for p in del_22] == [pago.id]
    assert del_22[0]["fecha"] == "2026-08-22"
    assert get_pagos_cliente(db, cliente.id, fecha=date(2026, 8, 23)) == []


def test_la_sesion_de_postgres_esta_en_hora_de_colombia(db):
    from sqlalchemy import text
    assert db.execute(text("show timezone")).scalar() == "America/Bogota"
    assert ZONA_HORARIA.key == "America/Bogota"
