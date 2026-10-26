##Conexion data base

import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

engine = create_engine(
    DATABASE_URL,
    echo=False,  # echo=True: ver el SQL generado, útil mientras aprendes
    # la sesión de Postgres en hora de Colombia: las fechas que devuelve y
    # now() quedan en esa zona, sin importar la configuración del servidor
    connect_args={"options": "-c timezone=America/Bogota"},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()