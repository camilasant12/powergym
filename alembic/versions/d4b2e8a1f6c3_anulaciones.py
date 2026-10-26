"""anulaciones: estado ANULADO en pagos y ANULADA en deudas

Revision ID: d4b2e8a1f6c3
Revises: 49fe3fda1c09
Create Date: 2026-10-26

Solo agrega valores a dos enums de PostgreSQL; no cambia ninguna tabla.
"""
from typing import Sequence, Union

from alembic import op


revision: str = 'd4b2e8a1f6c3'
down_revision: Union[str, Sequence[str], None] = '49fe3fda1c09'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE no puede correr dentro de la transacción normal de la migración
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE estado_pago ADD VALUE IF NOT EXISTS 'ANULADO'")
        op.execute("ALTER TYPE estado_deuda ADD VALUE IF NOT EXISTS 'ANULADA'")


def downgrade() -> None:
    # PostgreSQL no permite quitar un valor de un enum. Dejarlo es inofensivo:
    # el código anterior simplemente nunca lo usa.
    pass
