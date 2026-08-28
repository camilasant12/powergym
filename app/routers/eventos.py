from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.services.eventos import get_pagos_pendientes_aclaracion

router = APIRouter(
    prefix="/eventos",
    tags=["Eventos"],
)

@router.get("/pendientes")
def listar_pendientes(db: Session = Depends(get_db)):
    return get_pagos_pendientes_aclaracion(db=db)