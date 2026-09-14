from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.pagos import PagoCreate, PagoResponse
from app.services.pagos import get_pagos_pendientes_aclaracion, registrar_pago


router = APIRouter(
    prefix="/pagos",
    tags=["Pagos"],
)

@router.post("", response_model=PagoResponse)
def crear_pago(
    data: PagoCreate,
    db: Session = Depends(get_db),
):
    try:
        pago = registrar_pago(
            db=db,
            cliente_id=data.cliente_id,
            monto_total=data.monto_total,
            metodo_pago=data.metodo_pago,
            lineas=[linea.model_dump() for linea in data.lineas],
            reportado_por=data.reportado_por,
        )

        return pago

    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=str(e),
        )

@router.get("/pendientes")
def listar_pendientes(db: Session = Depends(get_db)):
    return get_pagos_pendientes_aclaracion(db=db)