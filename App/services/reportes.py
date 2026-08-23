from datetime import date, datetime, time
from decimal import Decimal
from sqlalchemy import func as sqlfunc
from sqlalchemy.orm import Session
from App.models.models import EstadoPago, Pago

def get_cierre_diario(db: Session, fecha: date | None = None) -> dict:
    """
    Cierre de caja de un día específico (hoy por defecto).
    Desglosa por método de pago Y por categoría (membresía vs producto),
    porque un solo pago puede tener líneas de ambas categorías.
    """
    if fecha is None:
        fecha = date.today()

    inicio_dia = datetime.combine(fecha, time.min)
    fin_dia = datetime.combine(fecha, time.max)

    pagos_del_dia = (
        db.query(Pago)
        .filter(
            Pago.timestamp >= inicio_dia,
            Pago.timestamp <= fin_dia,
            Pago.estado == EstadoPago.CONFIRMADO,  # los pendientes de aclaración no cuentan aún
        )
        .all()
    )

    por_metodo: dict[str, Decimal] = {}
    por_categoria: dict[str, Decimal] = {}
    total_general = Decimal("0")

    for pago in pagos_del_dia:
        metodo = pago.metodo_pago.value
        por_metodo[metodo] = por_metodo.get(metodo, Decimal("0")) + pago.monto_total
        total_general += pago.monto_total

        for linea in pago.lineas:
            categoria = linea.tipo.value
            por_categoria[categoria] = por_categoria.get(categoria, Decimal("0")) + linea.monto

    pendientes_aclaracion = (
        db.query(Pago)
        .filter(
            Pago.timestamp >= inicio_dia,
            Pago.timestamp <= fin_dia,
            Pago.estado == EstadoPago.PENDIENTE_ACLARACION,
        )
        .count()
    )

    return {
        "fecha": fecha,
        "total_general": total_general,
        "por_metodo_pago": por_metodo,
        "por_categoria": por_categoria,
        "cantidad_pagos": len(pagos_del_dia),
        "pendientes_de_aclaracion": pendientes_aclaracion,
    }