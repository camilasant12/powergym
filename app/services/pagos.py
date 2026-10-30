# app/services/pagos.py
from datetime import date
from decimal import Decimal
from sqlalchemy.orm import Session
from app.models.models import Pago, PagoLinea, MetodoPago, EstadoPago, TipoPago
from app.services.clientes import asegurar_cliente
from app.services import fechas
from app.services.eventos import registrar_evento
from app.services.membresias import activar_membresia
from app.services.deudas import registrar_deuda


#Register a payment in the database. If the payment is confirmed, renew the membership if applicable. Returns the created Pago object.
def registrar_pago(
    db: Session,
    cliente_id: int | None,
    monto_total: Decimal,
    metodo_pago: MetodoPago,
    lineas: list[dict],  # [{"tipo": TipoPago, "monto": Decimal, "producto_servicio_id": int | None}]
    reportado_por: str,
    mensaje_original: str,
    comprobante_url: str | None = None,
    cliente_nombre: str | None = None, 
    commit: bool = True,
    telefono: str | None = None,
    fecha_inicio=None,
) -> Pago:

    cliente_id = asegurar_cliente(db, cliente_id, cliente_nombre, telefono)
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
            tipo_membresia_id=linea.get("tipo_membresia_id"),
        ))

    # Si hay una línea de membresía y el pago quedó confirmado, renovar automáticamente
    if estado == EstadoPago.CONFIRMADO:
        for linea in lineas:
            if linea["tipo"] == TipoPago.GYM and cliente_id:
                tipo_membresia_id = linea.get("tipo_membresia_id")

                if tipo_membresia_id is None:
                    raise ValueError(
                        "Una línea GYM debe indicar tipo_membresia_id"
                    )

                activar_membresia(
                    db=db,
                    cliente_id=cliente_id,
                    tipo_membresia_id=tipo_membresia_id,
                    reportado_por=reportado_por,
                    mensaje_original=mensaje_original,
                    pago_id=pago.id,
                    fecha_inicio=fecha_inicio,
                )
               

    registrar_evento(
        db,
        tipo="PAYMENT_RECEIVED",
        cliente_id=cliente_id,
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
        estado=estado.value,
        ref_pago_id=pago.id,
    )

    if commit:
        db.commit()
        db.refresh(pago)
    else:
        db.flush()
    return pago

def registrar_venta_producto(
    db: Session,
    monto: Decimal,
    producto_servicio_id: int,
    metodo_pago: MetodoPago,
    reportado_por: str,
    mensaje_original: str,
    cliente_id: int | None = None,  # None es válido y común (turista, walk-in)
) -> Pago:
    return registrar_pago(
        db=db,
        cliente_id=cliente_id,
        monto_total=monto,
        metodo_pago=metodo_pago,
        lineas=[{
            "tipo": TipoPago.PRODUCTO,
            "monto": monto,
            "producto_servicio_id": producto_servicio_id,
        }],
        reportado_por=reportado_por,
        mensaje_original=mensaje_original,
    )

#register_partial_payment
def registrar_pago_parcial(
    db: Session, 
    cliente_id: int | None, 
    monto_pagado: Decimal, 
    monto_esperado: Decimal,
    metodo_pago: MetodoPago, 
    reportado_por: str, 
    mensaje_original: str,
    tipo_membresia_id: int | None = None, 
    producto_servicio_id: int | None = None,
    cliente_nombre: str | None = None,
    telefono: str | None = None,
    fecha_inicio=None,
) -> dict:
    if monto_pagado >= monto_esperado:
        raise ValueError("monto_pagado debe ser menor que monto_esperado; usa register_payment para pagos completos")
    

    if tipo_membresia_id:
        lineas = [{
            "tipo": TipoPago.GYM,
            "monto": monto_pagado,
            "tipo_membresia_id": tipo_membresia_id,
        }]
    elif producto_servicio_id:
        lineas = [{
            "tipo": TipoPago.PRODUCTO,
            "monto": monto_pagado,
            "producto_servicio_id": producto_servicio_id,
        }]
    else:
        raise ValueError("Debe especificar tipo_membresia_id o producto_servicio_id")

    cliente_id = asegurar_cliente(db, cliente_id, cliente_nombre, telefono)
    if cliente_id is None:
        raise ValueError("Un pago parcial necesita un cliente")

    pago = registrar_pago(
        db, cliente_id=cliente_id, 
        monto_total=monto_pagado, 
        metodo_pago=metodo_pago,
        lineas=lineas, 
        reportado_por=reportado_por, 
        mensaje_original=mensaje_original,
        commit=False,
        fecha_inicio=fecha_inicio,
    )

    saldo_pendiente = monto_esperado - monto_pagado
    deuda = registrar_deuda(
        db, 
        cliente_id=cliente_id, 
        monto=saldo_pendiente,
        concepto="Saldo pendiente de pago parcial", 
        reportado_por=reportado_por,
        mensaje_original=mensaje_original, 
        commit=False,
        pago_id=pago.id,
    )

    db.commit()                      # un solo commit: pago + membresía + deuda, o nada
    db.refresh(pago)
    db.refresh(deuda)
    return {"pago": pago, "deuda": deuda}

def get_pagos_cliente(db: Session, cliente_id: int, fecha: date | None = None) -> list[dict]:
    """Pagos registrados de un cliente, del más reciente al más antiguo.
    Con fecha, solo los de ese día. Los anulados no se listan: para el agente, un pago
    anulado es como si nunca hubiera pasado (si no, respondería "sí pagó")."""
    query = db.query(Pago).filter(Pago.cliente_id == cliente_id, Pago.estado != EstadoPago.ANULADO)
    if fecha is not None:
        inicio, inicio_siguiente = fechas.limites_del_dia(fecha)
        query = query.filter(Pago.timestamp >= inicio, Pago.timestamp < inicio_siguiente)
    return [
        {
            "pago_id": p.id,
            "fecha": p.timestamp.astimezone(fechas.ZONA_HORARIA).date().isoformat(),
            "monto_total": str(p.monto_total),
            "metodo_pago": p.metodo_pago.value,
            "estado": p.estado.value,
            "lineas": [
                {
                    "tipo": l.tipo.value,
                    "monto": str(l.monto),
                    "concepto": (
                        l.tipo_membresia.nombre.value if l.tipo_membresia
                        else l.producto_servicio.nombre if l.producto_servicio
                        else None
                    ),
                }
                for l in p.lineas
            ],
        }
        for p in query.order_by(Pago.timestamp.desc()).all()
    ]


def get_pagos_pendientes_aclaracion(db: Session) -> list[Pago]:
    """Pagos que quedaron sin resolver -- monto no cuadró con las líneas declaradas."""
    return (
        db.query(Pago)
        .filter(Pago.estado == EstadoPago.PENDIENTE_ACLARACION)
        .order_by(Pago.timestamp.desc())
        .all()
    ) 