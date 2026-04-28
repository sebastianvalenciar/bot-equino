"""003: tabla ``asociacion`` + datos iniciales (listado Fedequinas).

Revision ID: 003_asociacion
Revises: 002_ix_prediccion_categoria
Create Date: 2026-04-20
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "003_asociacion"
down_revision = "002_ix_prediccion_categoria"
branch_labels = None
depends_on = None

# Coherente con ``logic.registro.ASOCIACIONES`` (orden estable para IDs secuenciales).
_ASOCIACIONES = (
    "ACODESILLA",
    "ACOPASOS",
    "AHCABALLOS",
    "ARCA",
    "ASDESILLA",
    "ASDECALDAS",
    "ASDECCA",
    "ASOCCIDENTE",
    "ASOCABA",
    "ASOCABALLOS",
    "ASOCALA",
    "ASOCENTRO",
    "ASOCUANTIA",
    "ASOGALO",
    "ASOPASO",
    "ASOPOTRO",
    "CABALGAR",
    "CABAQUIN",
    "CASCO",
    "CRINES",
    "FEDEQUINAS",
    "POTROS",
    "RIENDAS",
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("asociacion"):
        op.create_table(
            "asociacion",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("nombre", sa.String(length=100), nullable=False),
        )
        op.create_index(
            "ix_asociacion_nombre_unique",
            "asociacion",
            ["nombre"],
            unique=True,
        )

    cnt = bind.execute(sa.text("SELECT COUNT(*) FROM asociacion")).scalar()
    if int(cnt or 0) == 0:
        asociacion = sa.table(
            "asociacion",
            sa.column("nombre", sa.String(length=100)),
        )
        op.bulk_insert(
            asociacion,
            [{"nombre": n} for n in _ASOCIACIONES],
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("asociacion"):
        op.drop_table("asociacion")
