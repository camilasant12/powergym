"""El gateway pide el reporte ya redactado a esta ruta a la hora configurada."""
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


def test_mensaje_del_dia_devuelve_el_reporte_redactado():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)

    def override():
        with fabrica() as db:
            yield db

    app.dependency_overrides[get_db] = override
    try:
        r = TestClient(app).get("/reportes/mensaje-del-dia", params={"fecha": "2026-10-30"})
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["fecha"] == "2026-10-30"
    assert "Reporte del 30/10/2026" in cuerpo["respuesta"]


def test_sin_actividad_no_hay_reporte_que_enviar():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)

    def override():
        with fabrica() as db:
            yield db

    app.dependency_overrides[get_db] = override
    try:
        r = TestClient(app).get("/reportes/mensaje-del-dia",
                                params={"fecha": "2026-10-30", "solo_si_hay_actividad": "true"})
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
    assert r.json() == {"fecha": "2026-10-30", "respuesta": None}
