"""mensajes_raw: id del mensaje de WhatsApp (para no procesar dos veces el mismo)

Revision ID: c3a1f9d2e7b4
Revises: 2a94a31cfe47
Create Date: 2026-10-26 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3a1f9d2e7b4'
down_revision: Union[str, Sequence[str], None] = '2a94a31cfe47'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('mensajes_raw', sa.Column('mensaje_id', sa.String(length=100), nullable=True))
    op.create_unique_constraint('uq_mensajes_raw_mensaje_id', 'mensajes_raw', ['mensaje_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('uq_mensajes_raw_mensaje_id', 'mensajes_raw', type_='unique')
    op.drop_column('mensajes_raw', 'mensaje_id')
