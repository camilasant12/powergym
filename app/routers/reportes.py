from datetime import date
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.services.reportes import get_cierre_diario


router = APIRouter(
    prefix="/reportes",
    tags=["Reportes"],
)

@router.get("/cierre-diario")
def cierre_diario(fecha: date | None = None, db: Session = Depends(get_db)):
    return get_cierre_diario(db=db, fecha=fecha)


