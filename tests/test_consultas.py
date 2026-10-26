from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.models import (
    Cliente, Deuda, EstadoDeuda, EstadoMembresia, EstadoPago, Membresia,
    MetodoPago, Pago, PagoLinea, TipoMembresia, TipoMembresiaEnum, TipoPago,
)
from app.services.deudas import listar_clientes_con_deudas
from app.services.membresias import obtener_membresias_por_vencer
from app.services.reportes import get_cierre_diario


@pytest.fixture
def query_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def test_get_expiring_memberships_filters_and_orders(query_db):
    hoy = date(2026, 8, 22)
    tipo = TipoMembresia(
        nombre=TipoMembresiaEnum.MENSUALIDAD,
        dias=30,
        precio_referencia=Decimal("50000"),
    )
    ana = Cliente(nombre="Ana", telefono="111")
    bea = Cliente(nombre="Bea", telefono="222")
    query_db.add_all([tipo, ana, bea])
    query_db.flush()
    query_db.add_all([
        Membresia(cliente_id=ana.id, tipo_membresia_id=tipo.id,
                   fecha_inicio=hoy, fecha_fin=hoy + timedelta(days=2),
                   estado=EstadoMembresia.ACTIVA),
        Membresia(cliente_id=bea.id, tipo_membresia_id=tipo.id,
                   fecha_inicio=hoy, fecha_fin=hoy + timedelta(days=8),
                   estado=EstadoMembresia.ACTIVA),
    ])
    query_db.commit()

    result = obtener_membresias_por_vencer(query_db, days=7, as_of=hoy)

    assert [item["cliente_nombre"] for item in result] == ["Ana"]
    assert result[0]["dias_restantes"] == 2


def test_listar_clientes_con_deudas_groups_only_pending_debts(query_db):
    ana = Cliente(nombre="Ana")
    bea = Cliente(nombre="Bea")
    query_db.add_all([ana, bea])
    query_db.flush()
    query_db.add_all([
        Deuda(cliente_id=ana.id, monto=Decimal("10000"), reportado_por="Nana",
              estado=EstadoDeuda.PENDIENTE),
        Deuda(cliente_id=ana.id, monto=Decimal("5000"), reportado_por="Nana",
              estado=EstadoDeuda.PENDIENTE),
        Deuda(cliente_id=bea.id, monto=Decimal("20000"), reportado_por="Nana",
              estado=EstadoDeuda.PAGADA),
    ])
    query_db.commit()

    result = listar_clientes_con_deudas(query_db)

    assert len(result) == 1
    assert result[0]["cliente_nombre"] == "Ana"
    assert result[0]["total_debe"] == Decimal("15000.00")
    assert len(result[0]["detalle"]) == 2


def test_get_daily_close_uses_only_confirmed_payments_for_day(query_db):
    dia = date(2026, 8, 22)
    confirmado = Pago(
        monto_total=Decimal("55000"), metodo_pago=MetodoPago.NEQUI,
        reportado_por="Nana", timestamp=datetime(2026, 8, 22, 10),
        estado=EstadoPago.CONFIRMADO,
    )
    pendiente = Pago(
        monto_total=Decimal("9000"), metodo_pago=MetodoPago.EFECTIVO,
        reportado_por="Nana", timestamp=datetime(2026, 8, 22, 11),
        estado=EstadoPago.PENDIENTE_ACLARACION,
    )
    query_db.add_all([confirmado, pendiente])
    query_db.flush()
    query_db.add_all([
        PagoLinea(pago_id=confirmado.id, tipo=TipoPago.GYM, monto=Decimal("50000")),
        PagoLinea(pago_id=confirmado.id, tipo=TipoPago.PRODUCTO, monto=Decimal("5000")),
        PagoLinea(pago_id=pendiente.id, tipo=TipoPago.PRODUCTO, monto=Decimal("9000")),
    ])
    query_db.commit()

    result = get_cierre_diario(query_db, fecha=dia)

    assert result["total_general"] == Decimal("55000.00")
    assert result["por_metodo_pago"] == {"NEQUI": Decimal("55000.00")}
    assert result["por_categoria"] == {
        "GYM": Decimal("50000.00"),
        "PRODUCTO": Decimal("5000.00"),
    }
