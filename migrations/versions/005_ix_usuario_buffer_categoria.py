"""005: índice en usuario.buffer_categoria_id

Revision ID: 005_ix_usuario_buffer
Revises: 004_processed_messages
Create Date: 2026-04-30
"""
from alembic import op

revision = "005_ix_usuario_buffer"
down_revision = "004_processed_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_usuario_buffer_categoria",
        "usuario",
        ["buffer_categoria_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_usuario_buffer_categoria", table_name="usuario")
