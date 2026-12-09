"""006: eliminar tabla estado_global (legacy)

Revision ID: 006_drop_estado_global
Revises: 005_ix_usuario_buffer
Create Date: 2026-04-30
"""
from alembic import op
import sqlalchemy as sa

revision = "006_drop_estado_global"
down_revision = "005_ix_usuario_buffer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("estado_global"):
        op.drop_table("estado_global")


def downgrade() -> None:
    op.create_table(
        "estado_global",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("categoria_activa", sa.String(100), default="Ninguna"),
        sa.Column("tipo_competencia", sa.String(20), default="regular"),
        sa.Column("apuestas_abiertas", sa.Boolean(), default=False),
    )
