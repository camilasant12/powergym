from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.models.models import TipoPago, MetodoPago


class PagoLineaCreate(BaseModel):
    tipo: TipoPago
    monto: Decimal
    producto_servicio_id: int | None = None
    membresia_id: int | None = None


class PagoCreate(BaseModel):
    cliente_id: int | None = None
    monto_total: Decimal
    metodo_pago: MetodoPago
    reportado_por: str
    lineas: list[PagoLineaCreate]

class PagoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: int
    cliente_id: int | None
    monto_total: Decimal
    metodo_pago: MetodoPago
    reportado_por: str
    mensaje_original: str | None
    comprobante_url: str | None
    transcripcion_audio: str | None
    timestamp: date
    estado: str
    lineas: list[PagoLineaCreate]