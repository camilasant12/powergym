from datetime import date

from pydantic import BaseModel, ConfigDict

from app.models.models import EstadoMembresia


class MembresiaCreate(BaseModel):
    cliente_id: int
    fecha_inicio: date
    fecha_fin: date


class MembresiaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cliente_id: int
    fecha_inicio: date
    fecha_fin: date
    estado: EstadoMembresia