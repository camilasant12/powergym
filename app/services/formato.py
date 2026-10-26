# app/services/formato.py
"""Formato de texto compartido por los mensajes que el bot escribe en el grupo."""
from decimal import Decimal


def pesos(monto) -> str:
    """50000, Decimal('50000.00') o '50000.00' -> $50.000 (puntos de miles, como se escribe en Colombia)."""
    return "$" + f"{int(Decimal(str(monto))):,}".replace(",", ".")
