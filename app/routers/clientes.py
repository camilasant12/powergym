from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.cliente import ClienteResponse, ClienteCreate
from app.services.clientes import crear_cliente, listar_clientes_con_estado
from app.services.membresias import get_membresia_estado


router = APIRouter(
    prefix="/clientes",
    tags=["Clientes"],
)

@router.get("/{cliente_id}/estado")
def obtener_estado_cliente(
    cliente_id: int,
    db: Session = Depends(get_db),
):
    estado = get_membresia_estado(
        db=db,
        cliente_id=cliente_id,
    )

    if estado is None:
        raise HTTPException(
            status_code=404,
            detail="Cliente no encontrado",
        )

    return estado

@router.post("", response_model=ClienteResponse)
def registrar_cliente(
    data: ClienteCreate,
    db: Session = Depends(get_db),
):
    try:
            cliente = crear_cliente(
                db=db,
                nombre=data.nombre,
                telefono=data.telefono,
            )
    
            return cliente
    
    except ValueError as e:
            raise HTTPException(
                status_code=400,
                detail=str(e),
            )

@router.get("")
def listar_clientes(db: Session = Depends(get_db)):
    return listar_clientes_con_estado(db=db)