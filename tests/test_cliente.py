# tests/test_clientes.py
import pytest
from app.services.clientes import crear_cliente


def test_create_customer_nuevo(db):
    cliente = crear_cliente(db, nombre="Santiago Afanador", telefono="3123511268")
    assert cliente.id is not None
    assert cliente.nombre == "Santiago Afanador"


def test_create_customer_detecta_duplicado(db):
    crear_cliente(db, nombre="Santiago Afanador")
    with pytest.raises(ValueError):
        crear_cliente(db, nombre="Santiago Afanadr")