# tests/conftest.py
import os

# Los tests corren siempre contra la base local (SQLite en memoria), pase lo que pase en el .env.
# Debe fijarse antes de importar la app: load_dotenv no pisa variables que ya existen.
os.environ["GYM_BACKEND"] = "local"
# la mayoría de los tests supone el modelo original (dudas en silencio); los de preguntar lo activan aparte
os.environ["PREGUNTAR_DUDAS"] = "false"

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.database import Base
from app.models.models import Cliente

TEST_DATABASE_URL = "sqlite://"

from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
from sqlalchemy.pool import StaticPool
engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool)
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

@pytest.fixture(autouse=True)
def _sin_transferencias_recientes():
    """Los avisos de transferencia recientes viven en memoria: ningún test debe heredar los de otro."""
    from app.services import transferencias
    transferencias._RECIENTES.clear()
    yield
    transferencias._RECIENTES.clear()
