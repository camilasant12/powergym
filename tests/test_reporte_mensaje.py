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


def _pedir_vencimientos(monkeypatch, filas):
    from datetime import date
    from app.services import gym
    monkeypatch.setattr(gym, "obtener_membresias_por_vencer", lambda db, **k: filas)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)

    def override():
        with fabrica() as db:
            yield db

    app.dependency_overrides[get_db] = override
    try:
        return TestClient(app).get("/reportes/vencimientos", params={"fecha": "2026-11-23"}).json()
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)


def test_vencimientos_es_un_mensaje_aparte(monkeypatch):
    from datetime import date
    cuerpo = _pedir_vencimientos(monkeypatch, [
        {"cliente_nombre": "Ana Pérez", "fecha_fin": date(2026, 11, 23), "dias_restantes": 0}])
    assert cuerpo["fecha"] == "2026-11-23"
    assert "Vencen" in cuerpo["respuesta"] and "Ana Pérez" in cuerpo["respuesta"]


def test_sin_vencimientos_dice_que_hoy_no_se_vence_nadie(monkeypatch):
    assert "Hoy no se le vence a nadie" in _pedir_vencimientos(monkeypatch, [])["respuesta"]


def test_vencimientos_pide_solo_el_dia_de_hoy(monkeypatch):
    from app.services import gym
    pedidos = []
    monkeypatch.setattr(gym, "obtener_membresias_por_vencer", lambda db, **k: pedidos.append(k) or [])
    from app.services.reportes import mensaje_de_vencimientos
    mensaje_de_vencimientos(None)
    assert pedidos == [{"days": 1}]
