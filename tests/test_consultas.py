# Todas las respuestas a consultas las redacta el programa con plantillas fijas.
from datetime import date, timedelta
from decimal import Decimal

from app.services import fechas
from app.services.comandos import ComandoConocido, _dias_pedidos, _fecha_pedida, detectar_comando
from app.services.consultas import (
    texto_de_lecturas, texto_deuda_cliente, texto_deudores, texto_membresia, texto_pagos_cliente,
    texto_vencimientos,
)


def test_deudores_con_total_y_pesos():
    t = texto_deudores([{"cliente_nombre": "Ana Ruiz", "total_debe": Decimal("20000")},
                        {"cliente_nombre": "Luis Paz", "total_debe": 5000}])
    assert t.splitlines() == ["📒 Deudores (2) · total $25.000", "1. Ana Ruiz · $20.000", "2. Luis Paz · $5.000"]
    assert "🎉" in texto_deudores([])


def test_vencimientos_hoy_manana_y_dias():
    hoy = date(2026, 11, 12)
    lista = [{"cliente_nombre": "A", "dias_restantes": 0, "fecha_fin": hoy},
             {"cliente_nombre": "B", "dias_restantes": 1, "fecha_fin": hoy + timedelta(days=1)},
             {"cliente_nombre": "C", "dias_restantes": 2, "fecha_fin": "2026-11-14"}]
    assert texto_vencimientos(lista, 3).splitlines() == [
        "⏳ Vencen en los próximos 3 días (3)", "1. A · hoy", "2. B · mañana (13/11)", "3. C · en 2 días (14/11)"]
    assert texto_vencimientos([], 1) == "⏳ No hay membresías que venzan hoy."


def test_membresia_activa_vencida_y_sin_membresia():
    activa = {"estado": "ACTIVA", "tipo_membresia": "MENSUALIDAD", "fecha_fin": date(2026, 12, 3), "dias_restantes": 21}
    assert texto_membresia("Ana Ruiz", activa) == (
        "👤 Ana Ruiz\nMembresía: Mensualidad · ACTIVA · vence 03/12/2026 (faltan 21 días)")
    vencida = {"estado": "VENCIDA", "tipo_membresia": "QUINCENA", "fecha_fin": date(2026, 11, 1), "dias_restantes": -11}
    assert "VENCIDA · venció 01/11/2026 (hace 11 días)" in texto_membresia("Ana", vencida)
    assert "sin membresía registrada" in texto_membresia("Ana", {"estado": "SIN_MEMBRESIA", "fecha_fin": None})


def test_deuda_de_un_cliente():
    assert texto_deuda_cliente("Ana", "20000") == "👤 Ana\nDebe: $20.000"
    assert texto_deuda_cliente("Ana", "0") == "👤 Ana\nNo debe nada ✅"


def test_pagos_de_un_cliente():
    pagos = [{"pago_id": 45, "fecha": "2026-11-12", "monto_total": "50000", "metodo_pago": "NEQUI",
              "lineas": [{"tipo": "GYM", "monto": "50000", "concepto": "mensualidad"}]}]
    t = texto_pagos_cliente("Luis Paz", pagos, fechas.hoy())
    assert t.splitlines() == ["👤 Luis Paz · pagos de hoy (1)", "P45 · 12/11 · Mensualidad $50.000 · Nequi"]
    assert texto_pagos_cliente("Luis", [], date(2026, 6, 2)).splitlines() == [
        "👤 Luis · pagos del 02/06/2026", "Sin pagos registrados."]


def test_lecturas_del_modelo_se_convierten_en_texto_del_programa():
    lecturas = [{"tool": "get_customer_balance", "args": {"cliente_id": 7}, "resultado": {"saldo": "20000"}},
                {"tool": "get_customer_balance", "args": {"cliente_id": 7}, "resultado": {"saldo": "20000"}}]
    assert texto_de_lecturas(lecturas, {7: "Ana Ruiz"}) == "👤 Ana Ruiz\nDebe: $20.000"   # repetida: una sola vez
    assert texto_de_lecturas(lecturas, {}) is None          # sin nombre no se arriesga: responde el modelo
    assert texto_de_lecturas([], {7: "Ana"}) is None        # sin lecturas estándar: responde el modelo


def test_comandos_con_fecha_y_dias():
    hoy = fechas.hoy()
    assert detectar_comando("cierre de ayer") == ComandoConocido.CIERRE
    assert _fecha_pedida("Cierre de ayer") == hoy - timedelta(days=1)
    assert _fecha_pedida("cierre del 10/11") == date(hoy.year, 11, 10)
    assert _fecha_pedida("cierre del 10/11/2025") == date(2025, 11, 10)
    assert _fecha_pedida("cierre") is None
    assert detectar_comando("vencen en 7 días") == ComandoConocido.VENCIMIENTOS
    assert _dias_pedidos("vencen en 7 días") == 7
    assert _dias_pedidos("vencimientos") == 3
