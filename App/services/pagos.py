# app/services/pagos.py
from decimal import Decimal
from sqlalchemy.orm import Session
from App.models.models import Pago, PagoLinea, MetodoPago, EstadoPago, TipoPago
from App.services.eventos import registrar_evento
from App.services.membresias import renew_membership


#Register a payment in the database. If the payment is confirmed, renew the membership if applicable. Returns the created Pago object.
def register_payment(
    db: Session,
    cliente_id: int | None,
    monto_total: Decimal,
    metodo_pago: MetodoPago,
    lineas: list[dict],  # [{"tipo": TipoPago, "monto": Decimal, "producto_servicio_id": int | None}]
    reportado_por: str,
    mensaje_original: str,
    comprobante_url: str | None = None,
) -> Pago:
    # Regla dura: la suma de las líneas debe cuadrar con el monto total.
    # Si no cuadra, esto NO se resuelve solo -- se marca pendiente.
    suma_lineas = sum(l["monto"] for l in lineas)
    estado = EstadoPago.CONFIRMADO if suma_lineas == monto_total else EstadoPago.PENDIENTE_ACLARACION

    pago = Pago(
        cliente_id=cliente_id,
        monto_total=monto_total,
        metodo_pago=metodo_pago,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
        comprobante_url=comprobante_url,
        estado=estado,
    )
    db.add(pago)
    db.flush()  # para obtener pago.id antes del commit

    for linea in lineas:
        db.add(PagoLinea(
            pago_id=pago.id,
            tipo=linea["tipo"],
            monto=linea["monto"],
            producto_servicio_id=linea.get("producto_servicio_id"),
            membresia_id=linea.get("membresia_id"),
        ))

    # Si hay una línea de membresía y el pago quedó confirmado, renovar automáticamente
    if estado == EstadoPago.CONFIRMADO:
        for linea in lineas:
            if linea["tipo"] == TipoPago.GYM and cliente_id:
                renew_membership(db, cliente_id)

    registrar_evento(
        db,
        tipo="PAYMENT_RECEIVED",
        cliente_id=cliente_id,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
        estado=estado.value,
        ref_pago_id=pago.id,
    )

    db.commit()
    db.refresh(pago)
    return pago

#register_partial_payment
