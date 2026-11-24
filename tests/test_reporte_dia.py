# tests/test_reporte_dia.py
"""El reporte de fin de día: todo lo del día con sus números (P45, D12)."""
from decimal import Decimal

from app.models.models import MetodoPago, TipoMembresia, TipoMembresiaEnum, TipoPago
from app.services.aclaraciones import guardar_dudas
from app.services.anulaciones import anular_pago
from app.services.comandos import ComandoConocido, detectar_comando, ejecutar_comando
from app.services.deudas import registrar_deuda
from app.services.pagos import registrar_pago
from app.services.reportes import generar_reporte_dia


def _mensualidad(db):
    t = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _pagar(db, cliente, tipo, quien="Guillén"):
    return registrar_pago(
        db=db, cliente_id=cliente.id, monto_total=Decimal("50000"), metodo_pago=MetodoPago.EFECTIVO,
        lineas=[{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": tipo.id}],
        reportado_por=quien, mensaje_original="pagó mensualidad")


def test_el_reporte_lista_pagos_con_su_numero_y_el_total(db, cliente):
    pago = _pagar(db, cliente, _mensualidad(db))
    texto = generar_reporte_dia(db)
    assert f"P{pago.id}" in texto
    assert cliente.nombre in texto and "Mensualidad $50.000" in texto and "Guillén" in texto
    assert "Pagos (1) · total $50.000" in texto


def test_un_pago_anulado_sale_como_anulado_y_no_suma(db, cliente):
    pago = _pagar(db, cliente, _mensualidad(db))
    anular_pago(db, pago.id, anulado_por="Betty")
    texto = generar_reporte_dia(db)
    assert "No se registraron pagos hoy" in texto
    assert f"Anulados hoy (1)" in texto and f"P{pago.id}" in texto and "anulado por Betty" in texto


def test_el_reporte_incluye_deudas_y_dudas_con_su_estado(db, cliente):
    registrar_deuda(db, cliente.id, Decimal("15000"), reportado_por="Nana", mensaje_original="debe 15", concepto="rutina")
    pendiente, resuelta = guardar_dudas(db, "573001111111", reportado_por="Guillén", dudas=[
        {"pregunta": "¿Cuánto pagó Mario?", "texto_afectado": "Mario pagó"},
        {"pregunta": "¿Cuál Laura?", "texto_afectado": "Laura debe"}])
    from app.services.aclaraciones import resolver_aclaracion
    resolver_aclaracion(db, resuelta.id, respuesta="la de arriba")
    texto = generar_reporte_dia(db)
    assert "Deudas nuevas (1)" in texto and "debe $15.000 (rutina)" in texto
    assert f"Dudas pendientes (1)" in texto and f"D{pendiente.id} · Guillén" in texto
    assert "Resueltas hoy" not in texto and f"D{resuelta.id}" not in texto   # el reporte no lista las resueltas


def test_sin_dudas_no_se_muestra_nada_de_dudas(db):
    texto = generar_reporte_dia(db)
    assert "dudas" not in texto.lower()


def test_el_reporte_ya_no_trae_los_vencimientos(db, monkeypatch):
    from app.services import gym
    monkeypatch.setattr(gym, "obtener_membresias_por_vencer", lambda db, **k: [
        {"cliente_nombre": "Ana", "fecha_fin": __import__("datetime").date(2026, 11, 23), "dias_restantes": 1}])
    assert "vencer" not in generar_reporte_dia(db).lower() and "Ana" not in generar_reporte_dia(db)


def test_el_comando_reporte(db, cliente):
    assert detectar_comando("Reporte") == ComandoConocido.REPORTE
    assert detectar_comando("reporte del día") == ComandoConocido.REPORTE
    assert detectar_comando("dudas") == ComandoConocido.PENDIENTES
    _pagar(db, cliente, _mensualidad(db))
    assert "📋 Reporte del" in ejecutar_comando(db, ComandoConocido.REPORTE)


def test_el_comando_pendientes_lista_las_dudas_con_numero(db):
    a, = guardar_dudas(db, "573001111111", reportado_por="Guillén", dudas=[{"pregunta": "¿Cuánto?", "texto_afectado": "Mario pagó"}])
    assert f"D{a.id}" in ejecutar_comando(db, ComandoConocido.PENDIENTES)


def test_pesos_acepta_numero_decimal_y_texto():
    from app.services.formato import pesos
    assert pesos(50000) == pesos(Decimal("50000.00")) == pesos("50000.00") == "$50.000"
    assert pesos(1250000) == "$1.250.000"
