"""
Inicialización de la base de datos — ejecutar antes de Gunicorn / worker.

PostgreSQL (Docker / producción)
--------------------------------
1. ``pg_advisory_lock`` serializa ejecución entre contenedores que arranquen a
   la vez.
2. ``flask db upgrade`` (``upgrade()`` de Flask-Migrate) aplica la cadena
   Alembic; el esquema parte de ``models.py`` vía revisión ``baseline001``.

SQLite (tests / desarrollo local sin Postgres)
----------------------------------------------
``upgrade()`` también crea el esquema desde la migración baseline; después se
aplican parches incrementales legacy en ``_apply_sqlite_legacy_patches``.

**No** se usa ``pg_schema_sync`` ni ``db.create_all()`` como sustituto de
migraciones versionadas.

Uso en Docker (docker-compose.yml)
-----------------------------------
    web:    command: sh -c "python init_db.py && gunicorn ..."
    worker: command: sh -c "python init_db.py && python3 worker.py"
"""
from __future__ import annotations

from sqlalchemy import text

from app import _apply_sqlite_legacy_patches, create_app
from extensions import db
from flask_migrate import upgrade

_PG_LOCK_KEY = 7_625_314

app = create_app()

with app.app_context():
    if db.engine.dialect.name == "postgresql":
        with db.engine.connect() as lock_conn:
            lock_conn.execute(text(f"SELECT pg_advisory_lock({_PG_LOCK_KEY})"))
            try:
                upgrade()
                print("[init_db] Alembic upgrade aplicado (PostgreSQL).", flush=True)
            finally:
                lock_conn.execute(text(f"SELECT pg_advisory_unlock({_PG_LOCK_KEY})"))
    else:
        upgrade()
        print("[init_db] Alembic upgrade aplicado (SQLite).", flush=True)

if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
    _apply_sqlite_legacy_patches(app)
    print("[init_db] Parches SQLite legacy aplicados.", flush=True)

print("[init_db] Base de datos lista. ✓", flush=True)
