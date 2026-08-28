# tests/test_membresias.py
from datetime import date, timedelta
from decimal import Decimal
from app.models.models import Cliente, Membresia, EstadoMembresia, TipoMembresia, TipoMembresiaEnum
from app.services.membresias import obtener_membresias_por_vencer, activar_membresia, get_membresia_estado
from tests.conftest import db

 
def test_activar_membresia(db):
    cliente = Cliente(nombre="Ana Test")
    db.add(cliente)

    mensualidad_membresia = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad_membresia)
    db.commit()
    db.refresh(cliente)
    db.refresh(mensualidad_membresia)

    membresia = activar_membresia(db, cliente.id, mensualidad_membresia.id, reportado_por="test", mensaje_original="test")
    assert membresia.fecha_inicio == date.today()
    assert membresia.fecha_fin == date.today() + timedelta(days=mensualidad_membresia.dias)
    assert membresia.estado == EstadoMembresia.ACTIVA
    


def test_renovacion_adelantada_no_pierde_dias(db):
    """Si renueva ANTES de vencerse, la nueva membresía empieza el día después
    de que vencía la anterior, no hoy."""
    cliente = Cliente(nombre="Juan Test")
    db.add(cliente)
    mensualidad_membresia = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad_membresia)


    db.commit()
    db.refresh(cliente)
    db.refresh(mensualidad_membresia)

    # simulamos que ya tiene una membresía activa que vence en 5 días
    activar_membresia(db, cliente.id, mensualidad_membresia.id, reportado_por="test", mensaje_original="test")  # vence en 30 días desde hoy

    nueva = activar_membresia(db, cliente.id, mensualidad_membresia.id, reportado_por="test", mensaje_original="test")
    membresia_anterior_fecha_fin = date.today() + timedelta(days=mensualidad_membresia.dias)

    assert nueva.fecha_inicio == membresia_anterior_fecha_fin + timedelta(days=1)


def test_renovacion_tardia_no_regala_dias(db):
    """Si renueva DESPUÉS de vencerse, la nueva membresía empieza hoy,
    no desde la fecha de vencimiento pasada."""
    cliente = Cliente(nombre="María Test")
    db.add(cliente)

    mensualidad_membresia = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad_membresia)
    db.commit()
    db.refresh(cliente)
    db.refresh(mensualidad_membresia)

    # simulamos una membresía que ya venció hace 5 días, insertándola directo
    vencida = Membresia(
        cliente_id=cliente.id,
        fecha_inicio=date.today() - timedelta(days=35),
        fecha_fin=date.today() - timedelta(days=5),
        tipo_membresia_id=mensualidad_membresia.id,
        estado=EstadoMembresia.VENCIDA,
    )
    db.add(vencida)
    db.commit()

    db.refresh(cliente)
    db.refresh(mensualidad_membresia)
    db.refresh(vencida)

    nueva = activar_membresia(db, cliente.id, mensualidad_membresia.id, reportado_por="test", mensaje_original="test")
    assert nueva.fecha_inicio == date.today()


def test_get_membership_status_activa(db):
    cliente = Cliente(nombre="Pedro Test")
    db.add(cliente)

    mensualidad_membresia = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad_membresia)
    db.commit()
    db.refresh(cliente)
    db.refresh(mensualidad_membresia)

    activar_membresia(db, cliente.id, mensualidad_membresia.id, reportado_por="test", mensaje_original="test")
    status = get_membresia_estado(db, cliente.id)
    assert status["estado"] == "ACTIVA"
    assert status["dias_restantes"] == 30

def test_expiring_return_latest(db):
    cliente = Cliente(nombre="Lucia Test")
    db.add(cliente)
    mensualidad_membresia = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
    db.add(mensualidad_membresia)

    db.commit()
    db.refresh(cliente)
    db.refresh(mensualidad_membresia)

    # simulamos una membresía antigua, insertándola directo
    membresia_vencida = Membresia(
        cliente_id=cliente.id,
        fecha_inicio=date.today() - timedelta(days=65),
        fecha_fin=date.today() - timedelta(days=35),
        tipo_membresia_id=mensualidad_membresia.id,
        estado=EstadoMembresia.VENCIDA,
    )
    db.add(membresia_vencida)
    

    # simulamos una membresía actual, insertándola directo
    membresia_actual = Membresia(
        cliente_id=cliente.id,
        fecha_inicio=date.today() - timedelta(days=25),
        fecha_fin=date.today() + timedelta(days=5),
        tipo_membresia_id=mensualidad_membresia.id,
        estado=EstadoMembresia.ACTIVA,
    )
    db.add(membresia_actual)
    db.commit()
    db.refresh(cliente)
    db.refresh(membresia_vencida)
    db.refresh(membresia_actual)
    db.refresh(mensualidad_membresia)

    obtener_ultima_membresia = obtener_membresias_por_vencer(db, days=10, as_of=date.today())
    assert len(obtener_ultima_membresia) == 1
    assert obtener_ultima_membresia[0]["cliente_id"] == cliente.id