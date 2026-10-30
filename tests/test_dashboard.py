from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models.models import Cliente


def test_dashboard_muestra_listado_de_clientes():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as db:
        db.add(Cliente(nombre="Ana Dashboard", telefono="3001234567"))
        db.commit()

    def override_get_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = TestClient(app).get("/dashboard/clientes")
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)

    assert response.status_code == 200
    assert "Ana Dashboard" in response.text
    assert "3001234567" in response.text
    assert "Sin membresía" in response.text


# ---------- pantalla Hoy ----------
from contextlib import contextmanager
from decimal import Decimal

from app.models.models import (
    Aclaracion, EstadoAclaracion, EstadoPago, MetodoPago, Pago, TipoMembresia, TipoMembresiaEnum, TipoPago,
)
from app.services.pagos import registrar_pago


@contextmanager
def _dashboard_con_datos():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    with session_factory() as db:
        c = Cliente(nombre="Camilo Prueba", telefono="3001112222")
        t = TipoMembresia(nombre=TipoMembresiaEnum.MENSUALIDAD, dias=30, precio_referencia=Decimal("50000"))
        db.add_all([c, t])
        db.commit()
        pago = registrar_pago(
            db=db, cliente_id=c.id, monto_total=Decimal("50000"), metodo_pago=MetodoPago.EFECTIVO,
            lineas=[{"tipo": TipoPago.GYM, "monto": Decimal("50000"), "tipo_membresia_id": t.id}],
            reportado_por="Guillén", mensaje_original="pagó mensualidad")
        db.add(Aclaracion(telefono="573001111111", mensaje_original="Juan pagó 50 mil",
                          pregunta_generada="¿Qué Juan?", reportado_por="Guillén"))
        db.commit()
        pago_id = pago.id

    def override_get_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app), session_factory, pago_id
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)


def test_la_pantalla_hoy_muestra_pagos_y_dudas():
    with _dashboard_con_datos() as (client, _, pago_id):
        r = client.get("/dashboard/hoy")
    assert r.status_code == 200
    assert "Camilo Prueba" in r.text and "$50.000" in r.text and f"P{pago_id}" in r.text
    assert "Juan pagó 50 mil" in r.text and "¿Qué Juan?" in r.text


def test_anular_un_pago_desde_la_pantalla_hoy():
    with _dashboard_con_datos() as (client, session_factory, pago_id):
        r = client.post(f"/dashboard/hoy/anular/{pago_id}", data={"fecha": "2026-01-01", "motivo": "duplicado"},
                        follow_redirects=False)
        with session_factory() as db:
            estado = db.get(Pago, pago_id).estado
    assert r.status_code == 303 and "Anul" in r.headers["location"]
    assert estado == EstadoPago.ANULADO


def test_anular_dos_veces_avisa_sin_romperse():
    with _dashboard_con_datos() as (client, _, pago_id):
        client.post(f"/dashboard/hoy/anular/{pago_id}", data={"fecha": "2026-01-01"})
        r = client.post(f"/dashboard/hoy/anular/{pago_id}", data={"fecha": "2026-01-01"}, follow_redirects=False)
    assert r.status_code == 303 and "No%20se%20pudo%20anular" in r.headers["location"]


def test_responder_una_duda_que_no_existe_avisa():
    with _dashboard_con_datos() as (client, _, _):
        r = client.post("/dashboard/hoy/duda/999", data={"fecha": "2026-01-01", "respuesta": "x"}, follow_redirects=False)
    assert r.status_code == 303 and "No%20encuentro" in r.headers["location"]


def test_dashboard_raiz_lleva_a_hoy():
    r = TestClient(app).get("/dashboard", follow_redirects=False)
    assert r.headers["location"] == "/dashboard/hoy"
