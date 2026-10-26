# tests/test_modificacion_membresia.py
from datetime import date, timedelta
from decimal import Decimal
from app.services.fechas import hoy

import pytest

from app.models.models import (
    Cliente, Membresia, EstadoMembresia, TipoMembresia, TipoMembresiaEnum,
    Pago, MetodoPago, EstadoPago, Evento,
)
from app.services.membresias import activar_membresia, corregir_inicio_membresia

HOY = hoy()


def _cliente_y_mensualidad(db):
    cliente = Cliente(nombre="Julia Test")
    mensualidad = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add_all([cliente, mensualidad])
    db.commit()
    return cliente, mensualidad


def _pago(db, cliente):
    pago = Pago(cliente_id=cliente.id, monto_total=Decimal("50000"), metodo_pago=MetodoPago.EFECTIVO,
                reportado_por="test", mensaje_original="test", estado=EstadoPago.CONFIRMADO)
    db.add(pago)
    db.commit()
    return pago


def _pago_con_membresia(db, cliente, tipo):
    pago = _pago(db, cliente)
    membresia = activar_membresia(db, cliente.id, tipo.id, reportado_por="test",
                                  mensaje_original="test", pago_id=pago.id)
    db.commit()
    return pago, membresia


def test_actualizar_fecha_membresia(db):
    cliente, mensualidad = _cliente_y_mensualidad(db)
    pago, membresia = _pago_con_membresia(db, cliente, mensualidad)

    correccion = corregir_inicio_membresia(db, pago_id=pago.id, nueva_fecha_inicio=HOY - timedelta(days=3),
                                           reportado_por="test", motivo="se reportó tarde")
    assert correccion.fecha_inicio == HOY - timedelta(days=3)
    assert correccion.fecha_fin == HOY - timedelta(days=3) + timedelta(days=mensualidad.dias)
    assert membresia.estado == EstadoMembresia.ACTIVA


def test_la_correccion_queda_como_evento_y_no_toca_el_pago(db):
    cliente, mensualidad = _cliente_y_mensualidad(db)
    pago, membresia = _pago_con_membresia(db, cliente, mensualidad)
    inicio_antes, fin_antes, fecha_pago = membresia.fecha_inicio, membresia.fecha_fin, pago.timestamp
    nueva = HOY - timedelta(days=3)

    corregir_inicio_membresia(db, pago_id=pago.id, nueva_fecha_inicio=nueva,
                              reportado_por="Betty", motivo="se reportó tarde")

    evento = db.query(Evento).filter_by(tipo="MEMBRESIA_FECHA_CORREGIDA").one()
    assert evento.ref_pago_id == pago.id
    assert evento.cliente_id == cliente.id
    assert evento.reportado_por == "Betty"
    assert evento.mensaje_original == "se reportó tarde"
    assert evento.datos == {
        "anterior": {"fecha_inicio": inicio_antes.isoformat(), "fecha_fin": fin_antes.isoformat()},
        "nueva": {"fecha_inicio": nueva.isoformat(),
                  "fecha_fin": (nueva + timedelta(days=mensualidad.dias)).isoformat()},
    }
    # el pago marca el día en que se recibió la plata: no se corrige
    db.refresh(pago)
    assert pago.timestamp == fecha_pago


def test_rechaza_fecha_futura(db):
    cliente, mensualidad = _cliente_y_mensualidad(db)
    pago, membresia = _pago_con_membresia(db, cliente, mensualidad)

    with pytest.raises(ValueError, match="futura"):
        corregir_inicio_membresia(db, pago_id=pago.id, nueva_fecha_inicio=HOY + timedelta(days=1),
                                  reportado_por="test", motivo="test")
    db.refresh(membresia)
    assert membresia.fecha_inicio == HOY


def test_rechaza_si_se_solapa_con_la_membresia_anterior(db):
    """Renovación: la anterior termina hace 2 días; corregir a antes de ese día
    solaparía las dos membresías."""
    cliente, mensualidad = _cliente_y_mensualidad(db)
    previa = Membresia(cliente_id=cliente.id, tipo_membresia_id=mensualidad.id,
                       fecha_inicio=HOY - timedelta(days=32), fecha_fin=HOY - timedelta(days=2))
    db.add(previa)
    db.commit()
    pago, membresia = _pago_con_membresia(db, cliente, mensualidad)

    with pytest.raises(ValueError, match="Se solapa"):
        corregir_inicio_membresia(db, pago_id=pago.id, nueva_fecha_inicio=HOY - timedelta(days=4),
                                  reportado_por="test", motivo="test")
    # el mismo día en que termina la anterior también se solapa
    with pytest.raises(ValueError, match="Se solapa"):
        corregir_inicio_membresia(db, pago_id=pago.id, nueva_fecha_inicio=HOY - timedelta(days=2),
                                  reportado_por="test", motivo="test")
    db.refresh(membresia)
    assert membresia.fecha_inicio == HOY
    assert db.query(Evento).filter_by(tipo="MEMBRESIA_FECHA_CORREGIDA").count() == 0


def test_acepta_si_hay_espacio_despues_de_la_membresia_anterior(db):
    """La anterior terminó hace 10 días: corregir a hace 3 días no se solapa."""
    cliente, mensualidad = _cliente_y_mensualidad(db)
    previa = Membresia(cliente_id=cliente.id, tipo_membresia_id=mensualidad.id,
                       fecha_inicio=HOY - timedelta(days=40), fecha_fin=HOY - timedelta(days=10))
    db.add(previa)
    db.commit()
    pago, _ = _pago_con_membresia(db, cliente, mensualidad)

    correccion = corregir_inicio_membresia(db, pago_id=pago.id, nueva_fecha_inicio=HOY - timedelta(days=3),
                                           reportado_por="test", motivo="test")
    assert correccion.fecha_inicio == HOY - timedelta(days=3)


def test_rechaza_si_ya_tiene_una_membresia_posterior(db):
    cliente, mensualidad = _cliente_y_mensualidad(db)
    pago_1, _ = _pago_con_membresia(db, cliente, mensualidad)
    _pago_con_membresia(db, cliente, mensualidad)  # renovación encadenada después de la primera

    with pytest.raises(ValueError, match="posterior"):
        corregir_inicio_membresia(db, pago_id=pago_1.id, nueva_fecha_inicio=HOY - timedelta(days=3),
                                  reportado_por="test", motivo="test")


def test_rechaza_si_el_pago_no_genero_membresia(db):
    cliente, _ = _cliente_y_mensualidad(db)
    pago = _pago(db, cliente)  # ej. venta de producto: no crea membresía

    with pytest.raises(ValueError, match="no generó ninguna membresía"):
        corregir_inicio_membresia(db, pago_id=pago.id, nueva_fecha_inicio=HOY - timedelta(days=3),
                                  reportado_por="test", motivo="test")
