"""002: índice en prediccion_usuario.categoria_id para filtros/agregados por categoría.

Alineado con scripts/pg_index_audit.sql (COUNT / listados por categoria_id).

Revision ID: 002_ix_prediccion_categoria
Revises: baseline001
Create Date: 2026-04-17
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "002_ix_prediccion_categoria"
down_revision = "baseline001"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_prediccion_usuario_categoria_id"


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("prediccion_usuario"):
        return
    ix = {ix["name"] for ix in insp.get_indexes("prediccion_usuario")}
    if INDEX_NAME in ix:
        return
    op.create_index(
        INDEX_NAME,
        "prediccion_usuario",
        ["categoria_id"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("prediccion_usuario"):
        return
    ix = {ix["name"] for ix in insp.get_indexes("prediccion_usuario")}
    if INDEX_NAME not in ix:
        return
    op.drop_index(INDEX_NAME, table_name="prediccion_usuario")
