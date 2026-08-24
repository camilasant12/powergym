from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from App.database import get_db
from App.services.membresias import obtener_membresias_por_vencer


router = APIRouter(
    prefix="/membresias",
    tags=["Membresias"],
)

@router.get("/por-vencer")
def obtener_membresias_por_vencer(
    days: int = 7,
    db: Session = Depends(get_db),
):
    try:
        return obtener_membresias_por_vencer(
            db=db,
            days=days,
        )

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e),
        )
    

