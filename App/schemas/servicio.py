from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from App.models import TipoProductoServicio


class ProductoServicioCreate(BaseModel):
    nombre: str
    precio_referencia: Decimal
    tipo: TipoProductoServicio


class ProductoServicioResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    precio_referencia: Decimal
    tipo: TipoProductoServicio
    activo: bool