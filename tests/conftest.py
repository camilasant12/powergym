# tests/conftest.py
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.database import Base
from app.models.models import Cliente

TEST_DATABASE_URL = "postgresql+psycopg2://power_gym:powergym12.@localhost:5432/power_gym_test_db"

engine = create_engine(TEST_DATABASE_URL, connect_args={"options": "-c timezone=America/Bogota"})
TestSessionLocal = sessionmaker(bind=engine)


@pytest.fixture(scope="function")
def db():
    Base.metadata.create_all(bind=engine)  # crea todas las tablas antes del test
    session = TestSessionLocal()
    yield session                          # aquí es donde corre el test en sí
    session.close()
    Base.metadata.drop_all(bind=engine)    # borra todas las tablas después del test

@pytest.fixture
def cliente(db):
    cliente = Cliente(
        nombre="Santiago Afanador",
        telefono="3123511268",
    )

    db.add(cliente)
    db.commit()
    db.refresh(cliente)

    return cliente