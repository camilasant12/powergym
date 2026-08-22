# tests/test_clientes.py
import pytest
from App.services.clientes import create_customer


def test_create_customer_nuevo(db):
    cliente = create_customer(db, nombre="Santiago Afanador", telefono="3123511268")
    assert cliente.id is not None
    assert cliente.nombre == "Santiago Afanador"


def test_create_customer_detecta_duplicado(db):
    create_customer(db, nombre="Santiago Afanador")
    with pytest.raises(ValueError):
        create_customer(db, nombre="Santiago Afanadr")