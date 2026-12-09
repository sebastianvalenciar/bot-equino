"""007: agregar numero_orden a categoria_prediccion

Revision ID: 007_numero_orden
Revises: 006_drop_estado_global
Create Date: 2026-05-04
"""
from alembic import op
import sqlalchemy as sa

revision = "007_numero_orden"
down_revision = "006_drop_estado_global"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "categoria_prediccion",
        sa.Column("numero_orden", sa.Integer(), nullable=True, unique=True)
    )


def downgrade() -> None:
    op.drop_column("categoria_prediccion", "numero_orden")
