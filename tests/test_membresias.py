# tests/test_membresias.py
from datetime import date, timedelta
from App.models.models import Cliente
from App.services.membresias import register_membership, renew_membership, get_membership_status


def test_primera_membresia(db):
    cliente = Cliente(nombre="Ana Test")
    db.add(cliente)
    db.commit()
    db.refresh(cliente)

    membresia = register_membership(db, cliente.id)
    assert membresia.fecha_inicio == date.today()
    assert membresia.fecha_fin == date.today() + timedelta(days=30)


def test_renovacion_adelantada_no_pierde_dias(db):
    """Si renueva ANTES de vencerse, la nueva membresía empieza el día después
    de que vencía la anterior, no hoy."""
    cliente = Cliente(nombre="Juan Test")
    db.add(cliente)
    db.commit()
    db.refresh(cliente)

    # simulamos que ya tiene una membresía activa que vence en 5 días
    register_membership(db, cliente.id)  # vence en 30 días desde hoy

    nueva = renew_membership(db, cliente.id)
    membresia_anterior_fecha_fin = date.today() + timedelta(days=30)

    assert nueva.fecha_inicio == membresia_anterior_fecha_fin + timedelta(days=1)


def test_renovacion_tardia_no_regala_dias(db):
    """Si renueva DESPUÉS de vencerse, la nueva membresía empieza hoy,
    no desde la fecha de vencimiento pasada."""
    cliente = Cliente(nombre="María Test")
    db.add(cliente)
    db.commit()
    db.refresh(cliente)

    # simulamos una membresía que ya venció hace 5 días, insertándola directo
    from App.models.models import Membresia, EstadoMembresia
    vencida = Membresia(
        cliente_id=cliente.id,
        fecha_inicio=date.today() - timedelta(days=35),
        fecha_fin=date.today() - timedelta(days=5),
        estado=EstadoMembresia.VENCIDA,
    )
    db.add(vencida)
    db.commit()

    nueva = renew_membership(db, cliente.id)
    assert nueva.fecha_inicio == date.today()


def test_get_membership_status_activa(db):
    cliente = Cliente(nombre="Pedro Test")
    db.add(cliente)
    db.commit()
    db.refresh(cliente)

    register_membership(db, cliente.id)
    status = get_membership_status(db, cliente.id)
    assert status["estado"] == "ACTIVA"
    assert status["dias_restantes"] == 30