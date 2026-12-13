from fastapi import APIRouter
from pydantic import BaseModel

from app.services.transferencias import aviso_si_corresponde

router = APIRouter(prefix="/transferencias", tags=["Transferencias"])


class CorreoEntrante(BaseModel):
    texto: str


@router.post("/leer")
def leer(correo: CorreoEntrante):
    """
    El texto de un correo de Bancolombia. Si es un pago recibido en la cuenta del gimnasio, "respuesta" es el aviso
    para el grupo; si no, es null y "motivo" dice por qué se omite. No registra nada ni toca la base de datos.
    """
    aviso, motivo = aviso_si_corresponde(correo.texto)
    return {"respuesta": aviso, "motivo": motivo}
