from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.services.deudas import listar_clientes_con_deudas

router = APIRouter(
    prefix="/deudas",
    tags=["Deudas"],
)

@router.get("")
def listar_deudores(db: Session = Depends(get_db)):
    return listar_clientes_con_deudas(db=db)