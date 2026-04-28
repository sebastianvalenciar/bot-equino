"""
Runner standalone para la migración 001 (prediccion_actual VARCHAR → JSONB).

Uso:
    python migrations/run_001.py            # ejecuta upgrade
    python migrations/run_001.py downgrade  # ejecuta downgrade

Requisito: las variables POSTGRES_* deben estar en el entorno o en .env.
Se puede ejecutar dentro de Docker:
    docker compose exec web python migrations/run_001.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from app import create_app
from models import db

import migrations.standalone.legacy_001_jsonb as mig


class _OpShim:
    """Emula las operaciones de `alembic.op` sobre una conexión raw."""

    def __init__(self, conn):
        self._conn = conn

    def alter_column(self, table, column, *, new_column_name):
        self._conn.execute(text(
            f'ALTER TABLE "{table}" RENAME COLUMN "{column}" TO "{new_column_name}"'
        ))

    def add_column(self, table, col):
        type_str = col.type.compile(dialect=self._conn.dialect)
        parts = [f'ALTER TABLE "{table}" ADD COLUMN "{col.name}" {type_str}']
        if not getattr(col, "nullable", True):
            parts.append("NOT NULL")
        sd = getattr(col, "server_default", None)
        if sd is not None:
            default_val = sd.arg if hasattr(sd, "arg") else str(sd)
            parts.append(f"DEFAULT '{default_val}'")
        self._conn.execute(text(" ".join(parts)))

    def drop_column(self, table, column):
        self._conn.execute(text(
            f'ALTER TABLE "{table}" DROP COLUMN "{column}"'
        ))

    def execute(self, sql):
        self._conn.execute(text(sql))


def main():
    action = "upgrade"
    if len(sys.argv) > 1 and sys.argv[1].strip().lower() == "downgrade":
        action = "downgrade"

    app = create_app()
    with app.app_context():
        if "postgresql" not in db.engine.url.drivername:
            print("[migrate] ABORTADO: esta migración es exclusiva de PostgreSQL.",
                  flush=True)
            sys.exit(1)

        with db.engine.connect() as conn:
            row = conn.execute(text(
                "SELECT column_name, data_type "
                "FROM information_schema.columns "
                "WHERE table_name = 'usuario' "
                "  AND column_name = 'prediccion_actual'"
            )).fetchone()

            if row is None:
                print("[migrate] ABORTADO: columna 'prediccion_actual' no encontrada.",
                      flush=True)
                sys.exit(1)

            current_type = row[1].lower()

            if action == "upgrade" and current_type == "jsonb":
                print("[migrate] La columna ya es JSONB — nada que hacer.", flush=True)
                return
            if action == "downgrade" and current_type != "jsonb":
                print("[migrate] La columna ya es VARCHAR — nada que hacer.", flush=True)
                return

        with db.engine.begin() as conn:
            mig.op = _OpShim(conn)

            if action == "upgrade":
                print("[migrate] upgrade: VARCHAR → JSONB ...", flush=True)
                mig.upgrade()
                print("[migrate] upgrade completado. ✓", flush=True)
            else:
                print("[migrate] downgrade: JSONB → VARCHAR ...", flush=True)
                mig.downgrade()
                print("[migrate] downgrade completado. ✓", flush=True)


if __name__ == "__main__":
    main()
