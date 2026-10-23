# helper para loggear al ledger, usado por los demás
# app/services/eventos.py
from sqlalchemy.orm import Session
from app.models.models import Evento


def registrar_evento(
    db: Session,
    tipo: str,
    reportado_por: str,
    estado: str,
    cliente_id: int | None = None,
    mensaje_original: str | None = None,
    ref_pago_id: int | None = None,
    datos: dict | None = None,
) -> Evento:
    evento = Evento(
        tipo=tipo,
        cliente_id=cliente_id,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
        estado=estado,
        ref_pago_id=ref_pago_id,
        datos=datos,
    )
    db.add(evento)
    # ojo: NO hace commit aquí -- lo comitea quien llama (register_payment),
    # así el pago y su evento quedan en la misma transacción (o los dos, o ninguno)
    return evento

