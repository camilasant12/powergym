# app/services/pagos.py (o un archivo nuevo deudas.py, tu decides)
from app.models.models import Deuda, EstadoDeuda  
from decimal import Decimal
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models.models import Cliente
from app.services.eventos import registrar_evento
from app.services.clientes import asegurar_cliente


def registrar_deuda(
    db: Session,
    cliente_id: int | None,
    monto: Decimal,
    reportado_por: str,
    mensaje_original: str,
    concepto: str | None = None,
    cliente_nombre: str | None = None, 
    commit: bool = True,
    pago_id: int | None = None,  # pago parcial del que nace esta deuda (para poder anularla junto con él)
    telefono: str | None = None,
) -> Deuda:
    cliente_id = asegurar_cliente(db, cliente_id, cliente_nombre, telefono)
    if cliente_id is None:
        raise ValueError("Una deuda necesita un cliente")
    
    deuda = Deuda(
        cliente_id=cliente_id,
        monto=monto,
        concepto=concepto,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
        pago_id=pago_id,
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
    if commit:
        db.commit()
        db.refresh(deuda)
    else:
        db.flush()          # obtiene el id, pero no confirma: lo cierra quien llama
    return deuda
    
    

def get_customer_balance(db: Session, cliente_id: int) -> Decimal:
    deudas_pendientes = (
        db.query(Deuda)
        .filter(Deuda.cliente_id == cliente_id, Deuda.estado == EstadoDeuda.PENDIENTE)
        .all()
    )
    return sum((d.monto for d in deudas_pendientes), Decimal("0"))


def listar_clientes_con_deudas(db: Session) -> list[dict]:
    """Clientes con deudas pendientes, agrupadas por cliente."""
    deudas_pendientes = (
        db.query(Deuda)
        .filter(Deuda.estado == EstadoDeuda.PENDIENTE)
        .order_by(Deuda.fecha.asc())
        .all()
    )

    por_cliente: dict[int, dict] = {}
    for d in deudas_pendientes:
        if d.cliente_id not in por_cliente:
            por_cliente[d.cliente_id] = {
                "cliente_id": d.cliente_id,
                "cliente_nombre": d.cliente.nombre,
                "total_debe": Decimal("0"),
                "detalle": [],
            }
        por_cliente[d.cliente_id]["total_debe"] += d.monto
        por_cliente[d.cliente_id]["detalle"].append({
            "concepto": d.concepto,
            "monto": d.monto,
            "fecha": d.fecha,
        })

    return list(por_cliente.values())