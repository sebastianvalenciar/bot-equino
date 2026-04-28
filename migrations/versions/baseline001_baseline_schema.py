"""baseline001: esquema consolidado desde ``models.py`` + parches brownfield

- Crea tablas faltantes vía ``metadata.create_all`` (fuente única: SQLAlchemy).
- Añade ``usuario.estado``, ``buffer_categoria_id`` si la tabla existía sin ellas.
- Garantiza ``uq_pred_usuario_categoria`` en ``prediccion_usuario``.

**Downgrade:** elimina todas las tablas del metadata (destructivo). Antes de
``alembic downgrade`` en PostgreSQL de producción, ejecutar ``pg_dump`` o backup
equivalente.

Revision ID: baseline001
Revises:
Create Date: 2026-04-17
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect, text

revision = "baseline001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    import models  # noqa: F401 — registra tablas en metadata

    from extensions import db

    bind = op.get_bind()
    db.metadata.create_all(bind=bind)

    insp = inspect(bind)

    if insp.has_table("usuario"):
        col_names = {c["name"] for c in insp.get_columns("usuario")}
        if "estado" not in col_names:
            op.add_column(
                "usuario",
                sa.Column(
                    "estado",
                    sa.String(20),
                    nullable=False,
                    server_default=sa.text("'activo'"),
                ),
            )
        if "buffer_categoria_id" not in col_names:
            op.add_column(
                "usuario",
                sa.Column("buffer_categoria_id", sa.Integer(), nullable=True),
            )

    _ensure_prediccion_unique(bind, insp)


def _ensure_prediccion_unique(bind, insp) -> None:
    if not insp.has_table("prediccion_usuario"):
        return

    dialect = bind.dialect.name
    if dialect == "postgresql":
        bind.execute(
            text(
                """
DO $blk$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'uq_pred_usuario_categoria'
    ) THEN
        ALTER TABLE prediccion_usuario
            ADD CONSTRAINT uq_pred_usuario_categoria
            UNIQUE (usuario_id, categoria_id);
    END IF;
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $blk$;
"""
            )
        )
        return

    if _sqlite_has_prediccion_unique(insp):
        return

    with op.batch_alter_table("prediccion_usuario") as batch:
        batch.create_unique_constraint(
            "uq_pred_usuario_categoria",
            ["usuario_id", "categoria_id"],
        )


def _sqlite_has_prediccion_unique(insp) -> bool:
    for uq in insp.get_unique_constraints("prediccion_usuario"):
        if uq.get("name") == "uq_pred_usuario_categoria":
            return True
        cols = set(uq.get("column_names") or ())
        if cols == {"usuario_id", "categoria_id"}:
            return True
    for ix in insp.get_indexes("prediccion_usuario"):
        if ix.get("unique") and set(ix.get("column_names") or []) == {
            "usuario_id",
            "categoria_id",
        }:
            return True
    return False


def downgrade() -> None:
    import models  # noqa: F401

    from extensions import db

    bind = op.get_bind()
    db.metadata.drop_all(bind=bind)
