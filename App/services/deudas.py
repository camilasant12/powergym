# app/services/pagos.py (o un archivo nuevo deudas.py, tu decides)
from App.models.models import Deuda, EstadoDeuda  
from decimal import Decimal
from sqlalchemy.orm import Session
from App.services.eventos import registrar_evento


def register_debt(
    db: Session,
    cliente_id: int,
    monto: Decimal,
    reportado_por: str,
    mensaje_original: str,
    concepto: str | None = None,
) -> Deuda:
    deuda = Deuda(
        cliente_id=cliente_id,
        monto=monto,
        concepto=concepto,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
    )
    db.add(deuda)
    db.flush()

    registrar_evento(
        db,
        tipo="DEBT_REGISTERED",
        cliente_id=cliente_id,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
        estado="CONFIRMADO",
    )

    db.commit()
    db.refresh(deuda)
    return deuda

def get_customer_balance(db: Session, cliente_id: int) -> Decimal:
    deudas_pendientes = (
        db.query(Deuda)
        .filter(Deuda.cliente_id == cliente_id, Deuda.estado == EstadoDeuda.PENDIENTE)
        .all()
    )
    return sum((d.monto for d in deudas_pendientes), Decimal("0"))